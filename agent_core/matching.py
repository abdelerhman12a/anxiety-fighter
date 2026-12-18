"""Ranked shortlist across several rulebooks: eligibility, fit, time, deadline.

The audit answers "is this one programme worth my hours?". A founder applies to
several at once, so this module answers "which one first, and why?" - by scoring
every programme on the same core the audit uses (the five deterministic exclusion
checkers, then `scoring.evaluate`) and ordering the results on four keys:

    1. eligibility        PASS > CONDITIONAL > NOT_ASSESSED > FAIL
    2. fit                F_prog, highest first
    3. time feasibility   T_feas, highest first
    4. deadline proximity the soonest deadline first

Every row carries the sentence that decided it: the failing rule for a FAIL, the
undecidable rule for a CONDITIONAL, the first rule checked for a PASS. Nothing
here is invented - a row quotes a `[R-xx]` chunk from the rulebook or says that
no rule was extracted.

Pure standard library plus `agent_core`. No network, no model, no randomness, no
clock of its own: `now_utc` decides every clock-dependent value, so a replay is
reproducible.
"""
from __future__ import annotations

from dataclasses import dataclass, field, replace
from datetime import datetime, timezone
from typing import Any, Dict, List, Mapping, Optional, Sequence

from .deadlines import hours_remaining
from .exclusions import apply_exclusions
from .models import Gate, HardRule
from .scoring import evaluate

#: Lower rank wins. NOT_ASSESSED sits below CONDITIONAL on purpose: a programme
#: whose rulebook produced no eligibility rule has not been checked at all.
ELIGIBILITY_RANK: Dict[str, int] = {
    Gate.PASS.value: 0,
    Gate.CONDITIONAL.value: 1,
    Gate.NOT_ASSESSED.value: 2,
    Gate.FAIL.value: 3,
}

#: The four ranking keys, in the order they are applied. The panel prints this.
RANK_BASIS = (
    "eligibility (PASS > CONDITIONAL > NOT_ASSESSED > FAIL)",
    "fit (F_prog, highest first)",
    "time feasibility (T_feas, highest first)",
    "deadline proximity (soonest first)",
)

_NO_DEADLINE = float("inf")


def _gate_label(gate: Any) -> str:
    return str(getattr(gate, "value", gate) or "NOT_ASSESSED").upper()


def _as_utc(value: Any) -> Optional[datetime]:
    if value is None:
        return None
    if isinstance(value, datetime):
        return value if value.tzinfo else value.replace(tzinfo=timezone.utc)
    try:
        return datetime.fromisoformat(str(value))
    except (TypeError, ValueError):
        return None


def chunk_map_of(programme: Any, snapshot: Any = None) -> Dict[str, str]:
    """[R-xx] -> the exact sentence, read off the snapshot the programme came from."""
    source = snapshot if snapshot is not None else getattr(programme, "snapshot", None)
    out: Dict[str, str] = {}
    for chunk in getattr(source, "chunks", []) or []:
        out[str(getattr(chunk, "id", ""))] = str(getattr(chunk, "text", "") or "")
    return out


def _adopt_exclusions(profile: Any, programme: Any,
                      now_utc: Optional[datetime]) -> Any:
    """Apply the five deterministic checkers and adopt every verdict they can decide.

    This mirrors the audit path exactly: a checker that can decide a rule from facts
    the system holds (profile fields, the parsed deadline, the rule text) wins over
    the extractor's own answer, and a checker that cannot decide leaves the row alone.
    Same two core calls, same order, so a score here is the score the audit shows.
    """
    rules: List[HardRule] = list(getattr(programme, "hard_rules", []) or [])
    if not rules:
        return programme
    try:
        verdicts = apply_exclusions(profile, programme, now_utc=now_utc) or []
    except Exception:
        return programme
    by_id = {str(getattr(v, "id", "")): v for v in verdicts}
    updated: List[HardRule] = []
    changed = False
    for rule in rules:
        verdict = by_id.get(str(rule.id))
        if verdict is None or getattr(verdict, "satisfied", None) is None:
            updated.append(rule)
            continue
        satisfied = bool(verdict.satisfied)
        reason = "" if satisfied else str(getattr(verdict, "unclear_reason", "") or "")
        if rule.satisfied is not satisfied or rule.unclear_reason != reason:
            changed = True
        updated.append(replace(rule, satisfied=satisfied, unclear_reason=reason))
    if not changed:
        return programme
    try:
        scored = replace(programme, hard_rules=updated)
    except Exception:
        return programme
    snapshot = getattr(programme, "snapshot", None)
    if snapshot is not None:
        try:
            setattr(scored, "snapshot", snapshot)
        except Exception:
            pass
    return scored


def score_programme(profile: Any, programme: Any,
                    now_utc: Optional[datetime] = None) -> Dict[str, Any]:
    """One programme scored on the core, with the rule that decided its eligibility."""
    scored = _adopt_exclusions(profile, programme, now_utc)
    report = evaluate(profile, scored)
    gate = _gate_label(report.get("E"))
    gate_rows = [str(x) for x in (report.get("gate_rows") or [])]
    rules = list(getattr(scored, "hard_rules", []) or [])
    deadline_utc = _as_utc(getattr(programme, "deadline_utc", None))
    hours_left: Optional[float] = None
    if deadline_utc is not None:
        hours_left = round(float(hours_remaining(deadline_utc, now_utc)), 2)
    return {
        "programme_id": str(getattr(scored, "programme_id", "") or ""),
        "name": str(getattr(scored, "name", "") or ""),
        "eligibility": gate,
        "fit": float(report.get("F_prog", 0.0) or 0.0),
        "f_low": float(report.get("F_low", 0.0) or 0.0),
        "f_high": float(report.get("F_high", 0.0) or 0.0),
        "band": str(report.get("band", "") or ""),
        "c_gen": float(report.get("C_gen", 0.0) or 0.0),
        "c_leg": float(report.get("C_leg", 0.0) or 0.0),
        "b_leg": bool(report.get("B_leg")),
        "t_feas": float(report.get("T_feas", 0.0) or 0.0),
        "gate_reason": str(report.get("gate_reason", "") or ""),
        "gate_rows": gate_rows,
        "hours_required": float((report.get("rubric_inputs") or {}).get("hours_required", 0.0)),
        "hours_available": float(getattr(profile, "hours_available", 0.0) or 0.0),
        "hours_left": hours_left,
        "deadline_utc": deadline_utc,
        "deadline_raw": str(getattr(programme, "deadline_raw", "") or ""),
        "hard_rules": rules,
        "programme": scored,
    }


def _deciding_rule(programme: Any, gate: str,
                   gate_rows: Sequence[str]) -> Optional[HardRule]:
    """The hard rule that put this programme in its eligibility tier."""
    rules = list(getattr(programme, "hard_rules", []) or [])
    if not rules:
        return None
    by_id = {str(r.id): r for r in rules}
    for row_id in gate_rows or []:
        if row_id in by_id:
            return by_id[row_id]
    if gate in (Gate.PASS.value,):
        ordered = sorted(rules, key=lambda r: str(r.id))
        return ordered[0] if ordered else None
    return None


def _quote_of(rule: Optional[HardRule], chunks: Mapping[str, str]) -> str:
    if rule is None:
        return ""
    quote_id = str(getattr(rule, "quote_id", "") or "")
    return str(chunks.get(quote_id) or getattr(rule, "text", "") or "")


def _eligibility_reason(gate: str, rule: Optional[HardRule], quote: str,
                        gate_reason: str) -> str:
    """One sentence: the rule that decided the gate, then the gate it decided."""
    if rule is None:
        reason = gate_reason or ("no eligibility rule was extracted from the rulebook, "
                                 "so nothing was checked against a rule")
        return f"Nothing was checked: {reason}."
    label = f"[{rule.quote_id}] \"{quote}\""
    detail = str(getattr(rule, "unclear_reason", "") or "").strip()
    tail = f" ({detail})" if detail else ""
    if gate == Gate.FAIL.value:
        return f"{rule.id} is not met against {label}{tail}, so the gate is FAIL."
    if gate == Gate.CONDITIONAL.value:
        return (f"No deterministic checker could decide {rule.id} against {label}{tail}, "
                f"so the gate is CONDITIONAL, not PASS.")
    if gate == Gate.PASS.value:
        return (f"Every hard rule was decided and met, starting with {rule.id} {label}, "
                f"so the gate is PASS.")
    return f"{label} decides the gate {gate}."


def _fit_reason(row: Dict[str, Any]) -> str:
    return (f"Fit {row['fit']:.2f} from C_gen {row['c_gen']:.2f} / C_leg "
            f"{row['c_leg']:.2f} / T_feas {row['t_feas']:.2f}"
            + (" (a weight-3 legal rule is open)" if row["b_leg"] else ""))


def _time_reason(row: Dict[str, Any]) -> str:
    return (f"{row['hours_available']:.1f} h available against "
            f"{row['hours_required']:.1f} h required (T_feas {row['t_feas']:.1f})")


def _deadline_reason(row: Dict[str, Any]) -> str:
    hours = row.get("hours_left")
    if hours is None:
        return "no deadline captured, so it ranks last on deadline within its tier"
    raw = row.get("deadline_raw") or "as parsed"
    return f"deadline {raw}, {float(hours):.1f} h left"


def _compare(above: Dict[str, Any], below: Dict[str, Any]) -> str:
    """Why `below` sits under `above`, naming the first key that separated them."""
    name = above.get("name") or above.get("programme_id") or "the row above"
    if above["eligibility"] != below["eligibility"]:
        return (f"below {name} on eligibility ({below['eligibility']} after "
                f"{above['eligibility']})")
    if above["fit"] != below["fit"]:
        return (f"equal eligibility with {name}, lower fit "
                f"({below['fit']:.2f} < {above['fit']:.2f})")
    if above["t_feas"] != below["t_feas"]:
        return (f"equal eligibility and fit with {name}, lower time feasibility "
                f"({below['t_feas']:.2f} < {above['t_feas']:.2f})")
    above_hours = above.get("hours_left")
    below_hours = below.get("hours_left")
    if above_hours is None and below_hours is not None:
        return f"level with {name} on every score, and it has no deadline at all"
    if above_hours is not None and below_hours is not None and above_hours != below_hours:
        return (f"level with {name} on every score, later deadline "
                f"({below_hours:.1f} h left against {above_hours:.1f} h)")
    return "level on every ranking key; ordered by programme id so the list is stable"


@dataclass
class MatchRow:
    """One programme in the shortlist, with every reason that produced its rank."""

    rank: int
    programme_id: str
    name: str
    eligibility: str
    fit: float
    f_low: float
    f_high: float
    band: str
    c_gen: float
    c_leg: float
    b_leg: bool
    t_feas: float
    hours_required: float
    hours_available: float
    hours_left: Optional[float]
    deadline_raw: str
    deadline_utc: Optional[datetime]
    deciding_row_id: str = ""
    deciding_quote_id: str = ""
    deciding_quote: str = ""
    deciding_note: str = ""
    eligibility_reason: str = ""
    fit_reason: str = ""
    time_reason: str = ""
    deadline_reason: str = ""
    vs_previous: str = ""
    rank_reason: str = ""

    def to_dict(self) -> Dict[str, Any]:
        return {
            "rank": int(self.rank),
            "programme_id": self.programme_id,
            "name": self.name,
            "eligibility": self.eligibility,
            "fit": round(float(self.fit), 2),
            "f_low": round(float(self.f_low), 2),
            "f_high": round(float(self.f_high), 2),
            "band": self.band,
            "c_gen": round(float(self.c_gen), 2),
            "c_leg": round(float(self.c_leg), 2),
            "b_leg": bool(self.b_leg),
            "t_feas": round(float(self.t_feas), 2),
            "hours_required": round(float(self.hours_required), 2),
            "hours_available": round(float(self.hours_available), 2),
            "hours_left": None if self.hours_left is None else round(float(self.hours_left), 2),
            "deadline_raw": self.deadline_raw,
            "deadline_utc": (self.deadline_utc.isoformat()
                             if isinstance(self.deadline_utc, datetime) else None),
            "deciding_row_id": self.deciding_row_id,
            "deciding_quote_id": self.deciding_quote_id,
            "deciding_quote": self.deciding_quote,
            "deciding_note": self.deciding_note,
            "eligibility_reason": self.eligibility_reason,
            "fit_reason": self.fit_reason,
            "time_reason": self.time_reason,
            "deadline_reason": self.deadline_reason,
            "vs_previous": self.vs_previous,
            "rank_reason": self.rank_reason,
        }


@dataclass
class Shortlist:
    """The ranked rows plus the basis they were ranked on."""

    rows: List[MatchRow] = field(default_factory=list)
    basis: List[str] = field(default_factory=lambda: list(RANK_BASIS))
    now_utc: Optional[datetime] = None

    def __len__(self) -> int:
        return len(self.rows)

    def ids(self) -> List[str]:
        return [row.programme_id for row in self.rows]

    def to_dict(self) -> Dict[str, Any]:
        return {
            "rows": [row.to_dict() for row in self.rows],
            "basis": list(self.basis),
            "now_utc": (self.now_utc.isoformat()
                        if isinstance(self.now_utc, datetime) else None),
        }


def _sort_key(scored: Dict[str, Any]) -> tuple:
    hours = scored.get("hours_left")
    proximity = _NO_DEADLINE if hours is None else float(hours)
    return (
        ELIGIBILITY_RANK.get(scored["eligibility"], 2),
        -round(float(scored["fit"]), 2),
        -round(float(scored["t_feas"]), 2),
        proximity,
        scored["programme_id"],
    )


def _profile_for(profile: Any, programme_id: str) -> Any:
    """One profile for every programme, or one profile per programme id."""
    if isinstance(profile, Mapping):
        return profile.get(programme_id, profile.get("*"))
    return profile


def _clock_for(now_utc: Any, as_of: Optional[Mapping[str, Any]],
               programme_id: str) -> Optional[datetime]:
    """The instant a programme's clock-dependent checks are evaluated at."""
    if as_of:
        value = as_of.get(programme_id)
        if value is not None:
            return _as_utc(value)
    return _as_utc(now_utc)


def rank_programmes(profile: Any, programmes: Sequence[Any],
                    now_utc: Any = None,
                    chunk_maps: Optional[Mapping[str, Mapping[str, str]]] = None,
                    as_of: Optional[Mapping[str, Any]] = None
                    ) -> Shortlist:
    """Score every programme on the core, then rank on the four keys.

    `profile` is one founder profile, or a mapping of programme id -> profile when a
    programme carries its own profile overrides. `as_of` is a mapping of programme id
    -> the instant that programme's deadline checks are evaluated at, so a recorded
    run keeps the numbers it published instead of decaying with the wall clock.
    """
    scored_rows: List[Dict[str, Any]] = []
    for programme in programmes or []:
        if programme is None:
            continue
        pid = str(getattr(programme, "programme_id", "") or "")
        scored_rows.append(score_programme(
            _profile_for(profile, pid), programme,
            now_utc=_clock_for(now_utc, as_of, pid)))
    scored_rows.sort(key=_sort_key)

    rows: List[MatchRow] = []
    total = len(scored_rows)
    previous: Optional[Dict[str, Any]] = None
    for position, scored in enumerate(scored_rows, start=1):
        programme = scored["programme"]
        maps = dict((chunk_maps or {}).get(scored["programme_id"], {}) or {})
        chunks = maps or chunk_map_of(programme)
        rule = _deciding_rule(programme, scored["eligibility"], scored["gate_rows"])
        quote = _quote_of(rule, chunks)
        note = ""
        if rule is not None and not chunks:
            note = "quoted from the extracted rule text: no snapshot chunks were supplied"
        eligibility_reason = _eligibility_reason(
            scored["eligibility"], rule, quote, scored["gate_reason"])
        fit_reason = _fit_reason(scored)
        time_reason = _time_reason(scored)
        deadline_reason = _deadline_reason(scored)
        vs_previous = _compare(previous, scored) if previous is not None else ""
        if previous is None:
            rank_reason = (f"Rank 1 of {total}: it leads on eligibility. "
                           f"{eligibility_reason} {fit_reason}.")
        else:
            rank_reason = (f"Rank {position} of {total}: {vs_previous}. "
                           f"{eligibility_reason}")
        rows.append(MatchRow(
            rank=position,
            programme_id=scored["programme_id"],
            name=scored["name"],
            eligibility=scored["eligibility"],
            fit=scored["fit"],
            f_low=scored["f_low"],
            f_high=scored["f_high"],
            band=scored["band"],
            c_gen=scored["c_gen"],
            c_leg=scored["c_leg"],
            b_leg=scored["b_leg"],
            t_feas=scored["t_feas"],
            hours_required=scored["hours_required"],
            hours_available=scored["hours_available"],
            hours_left=scored["hours_left"],
            deadline_raw=scored["deadline_raw"],
            deadline_utc=scored["deadline_utc"],
            deciding_row_id=str(getattr(rule, "id", "") or ""),
            deciding_quote_id=str(getattr(rule, "quote_id", "") or ""),
            deciding_quote=quote,
            deciding_note=note,
            eligibility_reason=eligibility_reason,
            fit_reason=fit_reason,
            time_reason=time_reason,
            deadline_reason=deadline_reason,
            vs_previous=vs_previous,
            rank_reason=rank_reason,
        ))
        previous = scored
    return Shortlist(rows=rows, now_utc=now_utc)


def render_markdown(shortlist: Shortlist, profile: Any = None) -> str:
    """The shortlist as a page a founder can read or a funder can audit."""
    lines = ["# Shortlist - which programme first, and why", ""]
    if profile is not None:
        lines += [f"- Founder: {getattr(profile, 'name', '')}, age "
                  f"{getattr(profile, 'age', '')}, {getattr(profile, 'country', '')}, "
                  f"entity: {getattr(profile, 'entity_type', '')}",
                  f"- Hours available: {getattr(profile, 'hours_available', '')}", ""]
    lines += ["Ranked on, in order: " + "; ".join(shortlist.basis) + ".", ""]
    lines += ["| Rank | Programme | Eligibility | Fit | T_feas | Hours left |",
              "| --- | --- | --- | --- | --- | --- |"]
    for row in shortlist.rows:
        hours = "no deadline" if row.hours_left is None else f"{row.hours_left:.1f}"
        lines.append(f"| {row.rank} | {row.name} | {row.eligibility} | "
                     f"{row.fit:.2f} | {row.t_feas:.2f} | {hours} |")
    lines.append("")
    for row in shortlist.rows:
        lines += [f"## {row.rank}. {row.name}", "",
                  f"- Why here: {row.rank_reason}"]
        if row.deciding_quote_id:
            lines.append(f"- Deciding rule: `{row.deciding_row_id}` "
                         f"[{row.deciding_quote_id}] \"{row.deciding_quote}\"")
        lines += [f"- Time: {row.time_reason}",
                  f"- Deadline: {row.deadline_reason}",
                  f"- Confidence band: {row.f_low:.2f}-{row.f_high:.2f} ({row.band})", ""]
    lines += ["> A ranking, not a verdict: the per-programme GO / NO-GO, the action plan, "
              "the drill and the export stay behind the human checkpoint.", ""]
    return "\n".join(lines)
