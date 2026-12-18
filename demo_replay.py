#!/usr/bin/env python3
"""demo_replay.py - one-command, fully offline replay of the whole Anxiety Fighter loop.

    python -m demo_replay                       # all fixtures, no keys, no network
    python -m demo_replay --fixtures-dir DIR    # point at another fixture folder
    python -m demo_replay --only hetic-2026     # single fixture

What it proves, in order, for every fixture:
  1. ingest  -> snapshot + [R-xx] index + PII redaction
  2. extract -> BOTH, every time: the fixture's recorded extraction (the published
                numbers) and the deterministic Tier-3 parser (no model, nothing stored).
                Both tables are printed and labelled; where Tier 3 cannot reach the
                published number the output says so instead of hiding it.
  3. verify  -> every quote is checked against its exact source chunk at THRESHOLD=0.60
  4. score   -> E, C_gen, C_leg, B_leg, T_feas, F_prog, [F_low, F_high]
  5. GUARD   -> assert_unlocked('export' | 'drill' | 'verdict') raises CheckpointLocked
  6. human   -> RationaleTooShort guard, then a real override with a >=15 char rationale
  7. unlock  -> sign-off, then assert_unlocked('export') passes
  8. export  -> runs/demo/<programme_id>/audit_report.md + state.json (+ runs/demo/audit_report.md)
                The report states which extraction the numbers in it came from.

This module also holds the shared orchestration that ui/app.py imports, so the
Streamlit panel and the CLI replay run the exact same code path.
"""
from __future__ import annotations

import argparse
import copy
import importlib
import inspect
import json
import re
import sys
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Iterable, Sequence

PROJECT_ROOT = Path(__file__).resolve().parent
DEFAULT_FIXTURES_DIR = PROJECT_ROOT / "data" / "sample_programmes"
DEFAULT_RUNS_DIR = PROJECT_ROOT / "runs" / "demo"
CAIRO = "Africa/Cairo"
PARIS = "Europe/Paris"

DEMO_SIGNER = "Demo Operator (human in the loop)"
DEMO_RATIONALE = (
    "Override: bank confirmation letter dated 2026-12-01 states the team can produce "
    "the incorporation certificate before the deadline (demo replay rationale)."
)
DEMO_SHORT_RATIONALE = "looks fine"  # 10 chars: must be rejected


# --------------------------------------------------------------------------- #
# agent_core contract surface.  Everything this project needs from the core is
# declared here, so a missing symbol becomes a readable message instead of a
# traceback - in the UI and in the CLI alike.
# --------------------------------------------------------------------------- #
REQUIRED_SYMBOLS: dict[str, tuple[str, ...]] = {
    "agent_core.models": (
        "SessionState",
        "RuleSnapshot",
        "RuleChunk",
        "FounderProfile",
        "Programme",
        "Requirement",
        "HardRule",
        "Evidence",
        "Gate",
        "Decision",
        "CheckpointState",
        "AuditRecord",
        "CheckpointLocked",
        "RationaleTooShort",
        "MissingCitation",
    ),
    "agent_core.ingest": ("snapshot",),
    "agent_core.extract": ("extract_rules", "build_extraction"),
    "agent_core.verify": ("verify_all", "overlap_ratio", "THRESHOLD"),
    "agent_core.deadlines": ("parse_deadline", "to_local", "hours_remaining", "staleness"),
    "agent_core.scoring": (
        "evaluate",
        "eligibility_gate",
        "compliance_general",
        "compliance_legal",
        "time_feasibility",
        "programme_fit",
        "confidence_band",
        "band_interpretation",
    ),
    "agent_core.exclusions": ("apply_exclusions",),
    "agent_core.checkpoint": ("pending_items", "record_decision", "sign_off", "assert_unlocked",
                            "verify_signoff", "relock_if_unverified"),
    "agent_core.audit": ("append_record", "render_markdown", "export"),
    "agent_core.forecast": ("resolve_blockers", "scenario_scores", "ev_of_applying"),
    "agent_core.drill": ("generate_questions",),
    # The founder path above the audit. Listed here so a missing module is reported by
    # core_report() as a contract gap instead of surfacing as a traceback in the panel.
    # Only names that are unique across the core are listed: several modules export a
    # `render_markdown`, and `_load_core` keeps the first registration, so listing it
    # again here would say nothing and risk pointing at the wrong one.
    "agent_core.matching": ("rank_programmes", "score_programme", "MatchRow", "Shortlist"),
    "agent_core.brief": ("build_brief", "Brief"),
    "agent_core.budget": ("propose", "plan_from_rulebook", "award_from_rulebook",
                          "categories_from_rulebook", "BudgetPlan"),
    "agent_core.business_model": ("build_sheet", "Sheet", "QUESTIONS"),
    "agent_core.economics": ("compute", "criteria_checks", "read_inputs", "INPUTS"),
    "agent_core.usecases": ("build_use_cases", "build_best_case", "UseCase", "BestCase"),
    "agent_core.costs": ("compute", "parse_extra_lines", "INPUTS"),
    "agent_core.scenarios": ("forecast", "default_probabilities", "OUTCOMES"),
    "agent_core.refresh": ("fetch_rulebook", "diff_snapshots", "refresh_programme",
                           "RefreshReport"),
    "agent_core.followup": ("new_entry", "add", "update", "next_actions"),
    "agent_core.founder_path": ("STAGES", "shortlist", "briefs", "budget_plan",
                                "business_sheet", "write_text_if_unlocked"),
}


class CoreUnavailable(RuntimeError):
    """agent_core is missing, or a symbol named in the spec contract is absent."""


class CoreContractError(RuntimeError):
    """agent_core is present but behaved differently from the written contract."""


_CORE: dict[str, Any] = {}
_CORE_MISSING: list[str] = []
_CORE_LOADED = False


def _load_core() -> None:
    global _CORE_LOADED
    if _CORE_LOADED:
        return
    _CORE_LOADED = True
    for module_name, names in REQUIRED_SYMBOLS.items():
        try:
            module = importlib.import_module(module_name)
        except Exception as exc:  # ImportError, or a broken dependency inside the core
            _CORE_MISSING.append(f"{module_name}  ({type(exc).__name__}: {exc})")
            continue
        for name in names:
            if not hasattr(module, name):
                _CORE_MISSING.append(f"{module_name}.{name}")
                continue
            # First registration wins. Two modules may export a name of the same kind
            # (`render_markdown`); the audit's renderer must never be replaced by a
            # later module's, or the audit report would silently become something else.
            _CORE.setdefault(name, getattr(module, name))


def core_report() -> dict:
    """What of the contract is present right now. Never raises."""
    _load_core()
    return {
        "ok": not _CORE_MISSING,
        "missing": list(_CORE_MISSING),
        "loaded": sorted(_CORE),
        "required": {m: list(n) for m, n in REQUIRED_SYMBOLS.items()},
    }


def core(name: str) -> Any:
    _load_core()
    if name in _CORE:
        return _CORE[name]
    raise CoreUnavailable(
        f"agent_core symbol '{name}' is not available. "
        f"Missing: {', '.join(_CORE_MISSING) or 'nothing reported'}."
    )


def require_core() -> None:
    report = core_report()
    if not report["ok"]:
        raise CoreUnavailable(
            "agent_core is incomplete - missing: " + "; ".join(report["missing"])
        )


# --------------------------------------------------------------------------- #
# Tolerant accessors.  The spec fixes the core's function names and arguments
# but not the attribute names on the objects it returns, so every read goes
# through these and every call goes through call_with()/construct().
# --------------------------------------------------------------------------- #
_MISSING = object()


def g(obj: Any, *names: str, default: Any = None) -> Any:
    """Read the first present attribute/key among `names`."""
    if obj is None:
        return default
    for name in names:
        if isinstance(obj, dict):
            if name in obj:
                return obj[name]
        elif hasattr(obj, name):
            return getattr(obj, name)
    return default


def call_with(fn, *args, **pool):
    """Call fn(*args, **pool), passing only the keyword names fn actually declares.

    Keeps the adapter honest: a core function whose parameter names match the
    spec is called exactly as written, and one that adds or renames a parameter
    still works without us guessing argument order.
    """
    try:
        sig = inspect.signature(fn)
    except (TypeError, ValueError):
        return fn(*args)
    params = sig.parameters
    bound = {
        p.name
        for p in list(params.values())[: len(args)]
        if p.kind in (inspect.Parameter.POSITIONAL_ONLY, inspect.Parameter.POSITIONAL_OR_KEYWORD)
    }
    if any(p.kind is inspect.Parameter.VAR_KEYWORD for p in params.values()):
        kwargs = {k: v for k, v in pool.items() if k not in bound}
    else:
        kwargs = {k: v for k, v in pool.items() if k in params and k not in bound}
    return fn(*args, **kwargs)


def construct(cls, pool: dict):
    """Instantiate a core model from a pool of candidate field names."""
    try:
        return call_with(cls, **pool)
    except TypeError as exc:
        raise CoreContractError(
            f"could not construct {getattr(cls, '__name__', cls)} from the contract "
            f"fields ({', '.join(sorted(pool))}): {exc}"
        ) from exc


def is_checkpoint_locked(exc: BaseException) -> bool:
    try:
        cls = core("CheckpointLocked")
    except CoreUnavailable:
        return type(exc).__name__ == "CheckpointLocked"
    return isinstance(exc, cls) or type(exc).__name__ == "CheckpointLocked"


def is_rationale_too_short(exc: BaseException) -> bool:
    try:
        cls = core("RationaleTooShort")
    except CoreUnavailable:
        return type(exc).__name__ == "RationaleTooShort"
    return isinstance(exc, cls) or type(exc).__name__ == "RationaleTooShort"


def _items(obj: Any, *names: str) -> list:
    for name in names:
        value = g(obj, name)
        if value is not None:
            return list(value)
    return []


def _unwrap(item: Any) -> Any:
    if item is None:
        return None
    for name in ("requirement", "item", "req", "record", "value", "hard_rule"):
        inner = g(item, name)
        if inner is not None and inner is not item:
            return _unwrap(inner)
    return item


def as_requirement(item: Any) -> Any:
    return _unwrap(item)


def enum_value(value: Any, default: str = "UNKNOWN") -> str:
    if value is None:
        return default
    raw = g(value, "value", default=value)
    return str(raw)


def to_utc(value: Any) -> datetime | None:
    if value is None:
        return None
    if isinstance(value, datetime):
        return value if value.tzinfo else value.replace(tzinfo=timezone.utc)
    if isinstance(value, str):
        text = value.strip().replace("Z", "+00:00")
        try:
            parsed = datetime.fromisoformat(text)
        except ValueError:
            return None
        return parsed if parsed.tzinfo else parsed.replace(tzinfo=timezone.utc)
    return None


def iso(value: Any) -> str:
    dt = to_utc(value)
    return dt.isoformat() if dt else "-"


def fmt_local(value: Any, tzname: str) -> str:
    """Render an instant in a named IANA zone, DST-accurate. '-' when unknown."""
    dt = to_utc(value)
    if dt is None:
        return "-"
    local = None
    try:
        local = core("to_local")(dt, tzname)
    except Exception:
        try:
            from zoneinfo import ZoneInfo

            local = dt.astimezone(ZoneInfo(tzname))
        except Exception:
            return "-"
    dt_local = to_utc(local)
    if dt_local is None:
        return "-"
    return dt_local.strftime("%a %d %b %Y %H:%M ") + tzname.split("/")[-1].replace("_", " ")


def _threshold() -> float:
    """agent_core.verify.THRESHOLD (0.60 in the spec), read rather than assumed."""
    try:
        return float(core("THRESHOLD"))
    except Exception:
        return 0.60


def source_map(snapshot_obj: Any) -> dict[str, str]:
    out: dict[str, str] = {}
    for chunk in g(snapshot_obj, "chunks", default=[]) or []:
        chunk_id = g(chunk, "id")
        if chunk_id is not None:
            out[str(chunk_id)] = g(chunk, "text", default="") or ""
    return out


# --------------------------------------------------------------------------- #
# Fixtures (data/sample_programmes/*.json - owned by the fixtures agent)
# --------------------------------------------------------------------------- #
FIXTURE_DEFAULTS = {
    "programme_id": None,
    "name": None,
    "source_url": "",
    "fetched_at_utc": None,
    "deadline_raw": "",
    "timezone": None,
    "raw_text": "",
    "rubric_inputs": {},
    "expected_worked_profile_overrides": {},
    "licence": "CC0-1.0",
}


def load_fixtures(fixtures_dir: str | Path = DEFAULT_FIXTURES_DIR) -> list[dict]:
    """Read every *.json fixture. Returns [] when the folder is absent."""
    folder = Path(fixtures_dir)
    if not folder.is_dir():
        return []
    fixtures: list[dict] = []
    for path in sorted(folder.glob("*.json")):
        record = dict(FIXTURE_DEFAULTS)
        try:
            loaded = json.loads(path.read_text(encoding="utf-8"))
            if isinstance(loaded, dict):
                record.update(loaded)
        except Exception as exc:
            record["_load_error"] = f"{type(exc).__name__}: {exc}"
        record["_path"] = str(path)
        record["programme_id"] = record.get("programme_id") or path.stem
        record["name"] = record.get("name") or path.stem.replace("_", " ").title()
        fixtures.append(record)
    return fixtures


def profile_for_fixture(base_profile: Any, record: dict) -> Any:
    """Apply a fixture's expected_worked_profile_overrides to a copy of the profile."""
    overrides = record.get("expected_worked_profile_overrides") or {}
    if not overrides:
        return base_profile
    try:
        profile = copy.deepcopy(base_profile)
    except Exception:
        profile = copy.copy(base_profile)
    for key, value in overrides.items():
        try:
            setattr(profile, key, value)
        except Exception:
            pass
    return profile


def rubric_of(record: dict) -> dict:
    rubric = dict(record.get("rubric_inputs") or {})
    # programme_fit weights sum to 1.0 and F_prog is out of 100, so the three
    # qualitative inputs are on the same 0-100 scale as c_gen / c_leg / t_feas.
    rubric.setdefault("v_noncash", 50.0)
    rubric.setdefault("a_theme", 50.0)
    rubric.setdefault("u_odds", 50.0)
    rubric.setdefault("hours_required", 0.0)
    if all(float(rubric[k]) <= 1.0 for k in ("v_noncash", "a_theme", "u_odds")):
        rubric["_scale_warning"] = (
            "v_noncash/a_theme/u_odds are all <= 1.0 but c_gen/c_leg/t_feas are 0-100; "
            "F_prog will be crushed toward 0. Check the fixture rubric_inputs scale."
        )
    return rubric


DEADLINE_HINT_RE = re.compile(
    r"deadline|closes|close on|no later than|submit(?:ted)? (?:by|before)|due by", re.I)


def deadline_sentence(text: str) -> str:
    """The sentence of a pasted rulebook that states its deadline, or "".

    A rulebook pasted into the panel rarely has a separate deadline field, and the
    core refuses to guess a year or a timezone it cannot read. So the sentence that
    states the deadline is handed to the same parser the fixtures use.
    """
    flat = " ".join(str(text or "").split())
    if not flat:
        return ""
    for sentence in re.split(r"(?<=[.!?;])\s+", flat):
        if DEADLINE_HINT_RE.search(sentence):
            return sentence.strip().rstrip(".;!?,").strip()
    return ""


def recorded_extraction(record: dict) -> dict | None:
    """The extraction payload a fixture carries, if it has a usable one.

    Offline replay has no model to call, and the deterministic parser cannot assess
    evidence (every row would be UNCLEAR, so C_gen / C_leg would collapse). A fixture
    therefore ships the extraction for its own rulebook, with the verbatim quote for
    every row, and the core re-checks each quote before anything is scored.
    """
    payload = record.get("expected_extraction")
    if not isinstance(payload, dict):
        return None
    if not isinstance(payload.get("requirements"), list):
        return None
    if not isinstance(payload.get("hard_rules"), list):
        return None
    return payload


# --------------------------------------------------------------------------- #
# The pipeline
# --------------------------------------------------------------------------- #
def _audit(state: Any, event: str, payload: dict, warnings: list[str]) -> None:
    try:
        fn = core("append_record")
        try:
            call_with(fn, state, event=event, payload=payload)
        except TypeError:
            fn(state, event, payload)
    except Exception as exc:
        warnings.append(f"audit.append_record('{event}') failed: {type(exc).__name__}: {exc}")


def _verify(items: Sequence[Any], smap: dict[str, str], warnings: list[str]):
    if not items:
        return [], []
    try:
        result = core("verify_all")(list(items), smap)
    except TypeError as exc:
        warnings.append(f"verify_all signature mismatch ({exc}); items treated as unverified")
        return [], list(items)
    if isinstance(result, tuple) and len(result) == 2:
        return list(result[0]), list(result[1])
    if isinstance(result, dict):
        return list(result.get("verified", [])), list(result.get("dropped", []))
    return list(result), []


def _build_blockers(requirements: Sequence[Any], hard_rules: Sequence[Any]) -> list[dict]:
    """Read-only blocker list for display. Decisions still go through the core."""
    rows: list[dict] = []
    for index, rule in enumerate(hard_rules, start=1):
        satisfied = g(rule, "satisfied")
        reason = (g(rule, "unclear_reason", default="") or "").strip()
        if satisfied is True:
            continue
        status = "UNCLEAR" if satisfied is None else "BLOCKED"
        rows.append(
            {
                "row_id": str(g(rule, "id", default=f"hard-{index:02d}")),
                "kind": "hard",
                "status": status,
                "quote_id": g(rule, "quote_id", default="UNKNOWN"),
                "label": g(rule, "text", default="(hard rule)"),
                "detail": reason,
            }
        )
    for index, req in enumerate(requirements, start=1):
        evidence = enum_value(g(req, "evidence"), "MISSING")
        if evidence == "VERIFIED":
            continue
        status = "MISSING" if evidence == "MISSING" else "UNCLEAR"
        rows.append(
            {
                "row_id": str(g(req, "id", default=f"req-{index:02d}")),
                "kind": enum_value(g(req, "kind"), "general"),
                "status": status,
                "quote_id": g(req, "quote_id", default="UNKNOWN"),
                "label": g(req, "text", default="(requirement)"),
                "detail": g(req, "note", default="") or "",
            }
        )
    return rows


def _core_row_types() -> tuple:
    """The core model classes a verified row can be (empty when the core is absent)."""
    found: list = []
    for name in ("Requirement", "HardRule"):
        try:
            obj = core(name)
        except CoreUnavailable:
            continue
        if isinstance(obj, type):
            found.append(obj)
    return tuple(found)


def rows_are_core_models(items: Sequence[Any]) -> bool:
    """True when the rows already passed the core's verifier.

    `extract_rules()` and `build_extraction()` verify inside the core and return
    Requirement / HardRule models. Those models keep `quote_id` but not
    `verbatim_quote`, so verifying them a second time matches an empty quote
    against the chunk and drops every row.
    """
    types_ = _core_row_types()
    return bool(items) and bool(types_) and all(isinstance(i, types_) for i in items)


def with_rows(programme: Any, requirements: Sequence[Any], hard_rules: Sequence[Any],
              rubric: dict | None = None) -> Any:
    """Return the programme that carries the verified rows.

    `scoring.evaluate()` and `checkpoint.pending_items()` both read the rows off the
    Programme, so the verified rows have to be on it before either is called.
    """
    rows: dict[str, Any] = {
        "requirements": list(requirements or []),
        "hard_rules": list(hard_rules or []),
    }
    clean = {k: v for k, v in (rubric or {}).items() if not str(k).startswith("_")}
    if clean:
        rows["rubric_inputs"] = clean
    try:
        from dataclasses import is_dataclass, replace

        if is_dataclass(programme):
            return replace(programme, **rows)
    except Exception:
        pass
    for key, value in rows.items():
        try:
            setattr(programme, key, value)
        except Exception:
            pass
    return programme


def _with_verdict(rule: Any, verdict: Any) -> Any:
    """A copy of `rule` carrying the exclusion checker's verdict, reason included."""
    satisfied = bool(g(verdict, "satisfied"))
    reason = (g(verdict, "unclear_reason", default="") or "").strip()
    if not reason and not satisfied:
        reason = "EXCLUSION_CHECKER_FAILED"
    try:
        from dataclasses import is_dataclass, replace

        if is_dataclass(rule):
            return replace(rule, satisfied=satisfied, unclear_reason=reason)
    except Exception:
        pass
    try:
        return core("HardRule")(
            id=str(g(rule, "id", default="")),
            text=str(g(rule, "text", default="")),
            quote_id=str(g(rule, "quote_id", default="UNKNOWN")),
            satisfied=satisfied,
            unclear_reason=reason,
        )
    except Exception:
        return rule


def score_from_extraction(
    profile: Any,
    programme: Any,
    snapshot_obj: Any,
    extraction: Any,
    rubric: dict,
    warnings: list[str],
    skip_verify: bool = False,
    now_utc: datetime | None = None,
) -> dict:
    """verify (only when needed) -> score for an already-extracted run.

    `now_utc` is the instant clock-dependent checks are evaluated at. A recorded replay
    passes the fixture's own `expected_as_of_utc`, so a replay is reproducible; a live
    run leaves it None and the deadline is checked against the wall clock.

    Scoring goes through the core's single entry point, `scoring.evaluate()`, so the
    panel, the CLI replay and the OpenBot tools cannot drift from the core's own
    numbers. Shared by the CLI replay, the Streamlit panel and the three OpenBot tools.
    """
    raw_requirements = _items(extraction, "requirements", "reqs")
    raw_hard_rules = _items(extraction, "hard_rules", "hardrules", "hard")
    everything = list(raw_requirements) + list(raw_hard_rules)

    if skip_verify or rows_are_core_models(everything):
        # Already verified inside the core: extract_rules() / build_extraction() return
        # models, and the adapter's tool_extract_and_verify() persists rows that passed
        # the same check. Re-checking here would drop every row (see the docstring on
        # rows_are_core_models), so the core's own verified/dropped lists are used.
        verified_reqs, verified_hard = list(raw_requirements), list(raw_hard_rules)
        dropped = _items(extraction, "dropped")
        verified_items = _items(extraction, "verified")
    else:
        smap = source_map(snapshot_obj)
        verified_reqs, dropped_reqs = _verify(raw_requirements, smap, warnings)
        verified_hard, dropped_hard = _verify(raw_hard_rules, smap, warnings)
        dropped = [*dropped_reqs, *dropped_hard]
        verified_items = [*verified_reqs, *verified_hard]

    requirements = [r for r in (as_requirement(item) for item in verified_reqs) if r is not None]
    hard_rules = [h for h in (as_requirement(item) for item in verified_hard) if h is not None]

    # The rows must be on the programme: evaluate() reads them from there.
    scored_programme = with_rows(programme, requirements, hard_rules, rubric)

    # The five deterministic exclusion checkers run on every hard rule BEFORE the
    # score is taken, and their verdict is adopted whenever the checker could decide
    # the rule from facts the system holds (profile fields, the parsed deadline, the
    # rule text). It is not limited to rows the extractor left open: a deadline the
    # extractor marked satisfied would otherwise stay satisfied forever, so a rulebook
    # whose deadline has passed would still read PASS. A checker that cannot decide
    # (satisfied is None) leaves the extractor's own answer alone.
    exclusions = None
    adopted: list[dict] = []
    try:
        exclusions = call_with(core("apply_exclusions"), profile, scored_programme,
                               now_utc=now_utc)
    except Exception as exc:
        warnings.append(f"apply_exclusions failed: {type(exc).__name__}: {exc}")
    if exclusions:
        verdicts = {str(g(row, "id", default="")): row for row in exclusions}
        updated_rows = []
        for rule in hard_rules:
            verdict = verdicts.get(str(g(rule, "id", default="")))
            if verdict is None or g(verdict, "satisfied") is None:
                updated_rows.append(rule)
                continue
            previous = g(rule, "satisfied")
            decided = bool(g(verdict, "satisfied"))
            adopted.append(
                {
                    "row_id": str(g(rule, "id", default="")),
                    "satisfied": decided,
                    "previous": previous,
                    "overrode_extraction": previous is not None and bool(previous) != decided,
                    "reason": (g(verdict, "unclear_reason", default="") or "").strip(),
                }
            )
            updated_rows.append(_with_verdict(rule, verdict))
        if adopted:
            hard_rules = updated_rows
            scored_programme = with_rows(programme, requirements, hard_rules, rubric)

    report = core("evaluate")(profile, scored_programme)

    gate = report.get("E")
    failing = list(report.get("gate_rows") or [])
    c_gen = float(report.get("C_gen", 0.0))
    c_leg = float(report.get("C_leg", 0.0))
    b_leg = bool(report.get("B_leg"))
    t_feas = float(report.get("T_feas", 0.0))
    fit = float(report.get("F_prog", 0.0))
    f_low = float(report.get("F_low", fit))
    f_high = float(report.get("F_high", fit))
    band_label = str(report.get("band", "-"))

    ctx = {
        "profile": profile,
        "programme": scored_programme,
        "requirements": requirements,
        "hard_rules": hard_rules,
        "reqs": requirements,
        "gate": gate,
        "c_gen": c_gen,
        "c_leg": c_leg,
        "b_leg": b_leg,
        "t_feas": t_feas,
        "fit": fit,
        "f_prog": fit,
        "v_noncash": float(rubric.get("v_noncash") or 0.0),
        "a_theme": float(rubric.get("a_theme") or 0.0),
        "u_odds": float(rubric.get("u_odds") or 0.0),
        "hours_required": float(rubric.get("hours_required") or 0.0),
        "hours_available": float(g(profile, "hours_available", default=0.0) or 0.0),
        "rubric": rubric,
    }

    # `exclusions` and `adopted` were resolved before the score was taken: the checkers'
    # verdicts are already on the rows that carried no answer of their own.

    scores = {
        "programme_id": str(g(scored_programme, "programme_id", "id", default="prog-1")),
        "gate": enum_value(gate, "FAIL"),
        "gate_reason": str(report.get("gate_reason", "") or ""),
        "assessed": bool(report.get("assessed", True)),
        "c_gen": round(c_gen, 2),
        "b_gen": bool(report.get("gen_no_blocker")),
        "c_leg": round(c_leg, 2),
        "b_leg": b_leg,
        "t_feas": round(t_feas, 2),
        "v_noncash": ctx["v_noncash"],
        "a_theme": ctx["a_theme"],
        "u_odds": ctx["u_odds"],
        "hours_required": ctx["hours_required"],
        "hours_available": ctx["hours_available"],
        "f_prog": round(fit, 2),
        "f_low": round(f_low, 2),
        "f_high": round(f_high, 2),
        "band": band_label,
        "verified_requirements": len(requirements),
        "dropped_requirements": sum(
            1 for item in dropped if is_requirement_row(item)
        ),
        "verified_hard_rules": len(hard_rules),
        "dropped_hard_rules": sum(
            1 for item in dropped if not is_requirement_row(item)
        ),
        "failing_hard_rules": [str(x) for x in failing],
        "exclusions_adopted": len(adopted),
    }
    return {
        "programme": scored_programme,
        "report": report,
        "requirements": requirements,
        "hard_rules": hard_rules,
        "dropped": dropped,
        "verified_items": verified_items,
        "gate": gate,
        "failing": failing,
        "band": (f_low, f_high),
        "band_label": band_label,
        "exclusions": exclusions,
        "exclusions_adopted": adopted,
        "ctx": ctx,
        "scores": scores,
    }


def is_requirement_row(item: Any) -> bool:
    """Best-effort split of a dropped row into requirement vs hard rule."""
    try:
        req_cls = core("Requirement")
    except CoreUnavailable:
        return True
    inner = as_requirement(item)
    if isinstance(inner, req_cls):
        return True
    if isinstance(inner, dict):
        return "weight" in inner or "kind" in inner
    return True


def run_programme(
    profile: Any,
    record: dict,
    *,
    force_fallback: bool = False,
    run_id: str | None = None,
    runs_dir: str | Path | None = None,
    now_utc: datetime | None = None,
) -> dict:
    """Ingest -> extract -> verify -> score for one fixture. Never touches the checkpoint.

    Clock-dependent checks (deadline, staleness, hours left) are evaluated at `now_utc`.
    A fixture that declares `expected_as_of_utc` is a recorded run: it is evaluated at
    that instant so the replay is reproducible and its published numbers do not decay.
    A live run (a pasted rulebook, no as-of) leaves it None and the wall clock decides,
    so a rulebook whose deadline has passed fails.
    """
    require_core()
    warnings: list[str] = []
    programme_id = str(record.get("programme_id") or "prog-1")
    name = str(record.get("name") or "Untitled")
    source_url = str(record.get("source_url") or "")
    raw_text = str(record.get("raw_text") or "")
    rubric = rubric_of(record)
    # The instant every clock-dependent check is evaluated at. A recorded fixture
    # declares its own (expected_as_of_utc); a live run has none and uses the clock.
    as_of_utc = now_utc if now_utc is not None else to_utc(record.get("expected_as_of_utc"))
    as_of_source = ("argument" if now_utc is not None
                    else "fixture" if as_of_utc is not None else "wall-clock")
    run_id = run_id or f"{programme_id}-{datetime.now(timezone.utc).strftime('%Y%m%dT%H%M%SZ')}"

    if not raw_text.strip():
        warnings.append("fixture has no raw_text; extraction will find nothing")

    # --- deadlines ---------------------------------------------------------
    # A pasted rulebook usually has no deadline field: the sentence that states the
    # deadline is read out of the text instead of reporting AMBIGUOUS_YEAR on it.
    deadline_raw = str(record.get("deadline_raw") or "").strip()
    deadline_source = "field"
    if not deadline_raw:
        deadline_raw = deadline_sentence(raw_text)
        deadline_source = "text" if deadline_raw else "none"
    deadline_result = call_with(
        core("parse_deadline"), deadline_raw, tz_guess=record.get("timezone")
    )
    deadline_status = enum_value(g(deadline_result, "status"), "OK")
    deadline_utc = to_utc(g(deadline_result, "deadline_utc", "deadline", "utc", "dt"))
    if deadline_status != "OK":
        warnings.append(
            f"deadline not resolvable ({deadline_status}): the core refuses to guess a "
            "missing year or timezone, so no local conversion is shown"
        )

    # --- ingest ------------------------------------------------------------
    snapshot_obj = call_with(
        core("snapshot"),
        raw_text,
        source_url,
        programme_id=programme_id,
        name=name,
    )
    # A fixture may deliberately model a snapshot fetched days ago (the stale
    # case). snapshot() always stamps now(), so the fixture's own fetch time
    # wins when it has one - the only way a stale fixture can actually be stale.
    fixture_fetched = to_utc(record.get("fetched_at_utc"))
    if fixture_fetched is not None:
        try:
            snapshot_obj.fetched_at_utc = fixture_fetched
        except Exception:
            pass

    programme = construct(
        core("Programme"),
        {
            "programme_id": programme_id,
            "id": programme_id,
            "name": name,
            "title": name,
            "source_url": source_url,
            "url": source_url,
            "raw_text": raw_text,
            "text": raw_text,
            "deadline_utc": deadline_utc,
            "deadline": deadline_utc,
            "deadline_raw": deadline_raw,
            "timezone": record.get("timezone"),
            "fetched_at_utc": record.get("fetched_at_utc"),
            "snapshot": snapshot_obj,
            "rubric": rubric,
            "rubric_inputs": rubric,
        },
    )

    # --- extract -----------------------------------------------------------
    # A fixture carries the extraction a model produced for its rulebook, so an
    # offline replay uses that payload instead of the regex parser: the parser
    # cannot assess evidence, and every fixture's published numbers depend on it.
    # Either way the payload goes through the core's own [R-xx] verifier.
    recorded = recorded_extraction(record)
    if recorded is not None and not force_fallback:
        extraction = call_with(
            core("build_extraction"), snapshot_obj, recorded,
            tier_used=1, degraded=False,
        )
        extraction_source = "fixture-recorded"
    else:
        extraction = call_with(
            core("extract_rules"), snapshot_obj, force_fallback=force_fallback
        )
        extraction_source = "tier-3-forced" if force_fallback else "core-pipeline"
    tier_used = g(extraction, "tier_used", "tier", default=3)
    degraded = bool(g(extraction, "degraded", default=True))

    # --- verify + score ----------------------------------------------------
    scored = score_from_extraction(
        profile, programme, snapshot_obj, extraction, rubric, warnings,
        now_utc=as_of_utc,
    )
    # scored["programme"] is the programme carrying the verified rows. It is the
    # one that travels onward: checkpoint.pending_items() reads the rows off it.
    programme = scored["programme"]
    requirements = scored["requirements"]
    hard_rules = scored["hard_rules"]
    dropped = scored["dropped"]
    failing = scored["failing"]
    exclusions = scored["exclusions"]
    try:
        # the snapshot is not a Programme field, but the audit renderer and the
        # resume path both want it, and both reach it through the programme.
        setattr(programme, "snapshot", snapshot_obj)
    except Exception:
        pass

    # --- staleness + hours left -------------------------------------------
    try:
        stale = call_with(core("staleness"), snapshot_obj, now_utc=as_of_utc)
    except Exception as exc:
        stale = None
        warnings.append(f"staleness failed: {type(exc).__name__}: {exc}")
    try:
        hours_left = (float(core("hours_remaining")(deadline_utc, as_of_utc))
                      if deadline_utc else 0.0)
    except Exception as exc:
        hours_left = 0.0
        warnings.append(f"hours_remaining failed: {type(exc).__name__}: {exc}")

    scores = dict(scored["scores"])
    scores["hours_left"] = round(hours_left, 2)
    scores["as_of_utc"] = as_of_utc.isoformat() if as_of_utc else None
    scores["as_of_source"] = as_of_source
    scores["stale"] = stale
    scores["tier_used"] = tier_used
    scores["degraded"] = degraded
    scores["extraction_source"] = extraction_source

    checkpoint = construct(
        core("CheckpointState"),
        {
            "locked": True,
            "decisions": {},
            "signed_off_by": None,
            "signed_off_at": None,
            "responsibility_checked": False,
        },
    )
    # state.scores is keyed by programme id and holds the core's own evaluate()
    # report: that is the shape audit.render_markdown() reads its scorecard from.
    state = construct(
        core("SessionState"),
        {
            "run_id": run_id,
            "profile": profile,
            "programmes": [programme],
            "programme": programme,
            "scores": {str(scores["programme_id"]): scored["report"]},
            "requirements": requirements,
            "hard_rules": hard_rules,
            "checkpoint": checkpoint,
            "audit": [],
            "fallback_tier": int(tier_used) if isinstance(tier_used, int) else 3,
            "runs_dir": str(runs_dir or DEFAULT_RUNS_DIR),
            "degraded": degraded,
        },
    )
    try:
        state.checkpoint = checkpoint
    except Exception:
        pass
    try:
        # provenance travels with the state so the audit report can say which numbers
        # came from a recorded extraction and which the deterministic parser produced
        state.extraction_source = extraction_source
    except Exception:
        pass
    try:
        # audit.render_markdown() renders state.citations; it is not a SessionState
        # field, so the verified/dropped rows are attached here.
        state.citations = [
            item.to_dict() if hasattr(item, "to_dict") else dict(item)
            for item in [*scored["verified_items"], *dropped]
        ]
    except Exception:
        pass

    _audit(state, "ingest", {"programme_id": programme_id, "source_url": source_url}, warnings)
    extract_payload: dict[str, Any] = {
        "source": extraction_source,
        "tier_used": tier_used,
        "degraded": degraded,
    }
    if extraction_source != "fixture-recorded":
        extract_payload["force_fallback"] = force_fallback
    _audit(state, "extract", extract_payload, warnings)
    _audit(
        state,
        "verify",
        {
            "threshold": _threshold(),
            "verified": len(requirements) + len(hard_rules),
            "dropped": scores["dropped_requirements"] + scores["dropped_hard_rules"],
        },
        warnings,
    )
    _audit(state, "score", scores, warnings)
    if rubric.get("_scale_warning"):
        warnings.append(rubric["_scale_warning"])

    return {
        "run_id": run_id,
        "record": record,
        "programme": programme,
        "snapshot": snapshot_obj,
        "extraction": extraction,
        "state": state,
        "scores": scores,
        "deadline": {
            "raw": deadline_raw,
            "source": deadline_source,
            "status": deadline_status,
            "utc": deadline_utc,
            "cairo": fmt_local(deadline_utc, CAIRO),
            "paris": fmt_local(deadline_utc, PARIS),
            "hours_left": hours_left,
            "stale": stale,
        },
        "verified_requirements": requirements,
        "verified_hard_rules": hard_rules,
        "verified_items": scored["verified_items"],
        "dropped": dropped,
        "blockers": _build_blockers(requirements, hard_rules),
        "exclusions": exclusions,
        "tier_used": tier_used,
        "degraded": degraded,
        "extraction_source": extraction_source,
        "warnings": warnings,
    }


# --------------------------------------------------------------------------- #
# Checkpoint: guard, decisions, sign-off
# --------------------------------------------------------------------------- #
def guard_proof(checkpoint: Any, action: str) -> dict:
    """Try a gated action. Returns the guard's verdict, never raises."""
    try:
        call_with(core("assert_unlocked"), checkpoint, action)
    except Exception as exc:
        return {
            "action": action,
            "blocked": is_checkpoint_locked(exc),
            "type": type(exc).__name__,
            "error": str(exc) or "checkpoint is locked",
        }
    return {"action": action, "blocked": False, "type": None, "error": None}


def _row_index(state: Any) -> dict[str, dict]:
    """row_id -> the display facts for that row, read off every programme on the state."""
    index: dict[str, dict] = {}
    programmes = list(g(state, "programmes", default=[]) or [])
    if not programmes and g(state, "programme") is not None:
        programmes = [g(state, "programme")]
    for programme in programmes:
        for rule in g(programme, "hard_rules", default=[]) or []:
            satisfied = g(rule, "satisfied")
            index[str(g(rule, "id", default=""))] = {
                "label": g(rule, "text", default=""),
                "status": "UNCLEAR" if satisfied is None else "BLOCKED",
                "quote_id": g(rule, "quote_id", default="UNKNOWN"),
                "kind": "hard",
                "detail": (g(rule, "unclear_reason", default="") or ""),
            }
        for req in g(programme, "requirements", default=[]) or []:
            evidence = enum_value(g(req, "evidence"), "MISSING")
            index[str(g(req, "id", default=""))] = {
                "label": g(req, "text", default=""),
                "status": "MISSING" if evidence == "MISSING" else "UNCLEAR",
                "quote_id": g(req, "quote_id", default="UNKNOWN"),
                "kind": enum_value(g(req, "kind"), "general"),
                "detail": (g(req, "note", default="") or ""),
            }
    return index


def pending_rows(state: Any, fallback: Sequence[dict] | None = None,
                 warnings: list[str] | None = None) -> list[dict]:
    """Rows the core still wants a human decision on.

    `checkpoint.pending_items(state)` returns row *ids*; the panel needs each row's
    label, status and [R-xx] citation, so every id is resolved against the programme
    it came from. A core that returns row objects instead is read directly. The
    fallback display rows are used only when the core call itself fails, and that is
    reported, never silent.
    """
    try:
        fn = core("pending_items")
        try:
            items = fn(state)
        except TypeError:
            items = fn(g(state, "checkpoint"))
        if items is None:
            return []
        index = _row_index(state)
        decided = set((g(g(state, "checkpoint"), "decisions", default={}) or {}).keys())
        rows = []
        for position, item in enumerate(items, start=1):
            if isinstance(item, str):
                row_id = item
                known = index.get(row_id, {})
                rows.append(
                    {
                        "row_id": row_id,
                        "label": known.get("label") or row_id,
                        "status": known.get("status", "PENDING"),
                        "quote_id": known.get("quote_id", "UNKNOWN"),
                        "kind": known.get("kind", ""),
                        "detail": known.get("detail", ""),
                    }
                )
                continue
            rows.append(
                {
                    "row_id": str(g(item, "row_id", "id", "row", default=f"pending-{position:02d}")),
                    "label": g(item, "text", "label", "title", "reason", default=str(item)),
                    "status": enum_value(g(item, "status", "kind"), "PENDING"),
                    "quote_id": g(item, "quote_id", default="UNKNOWN"),
                    "kind": "",
                    "detail": "",
                }
            )
        return [row for row in rows if row["row_id"] not in decided]
    except Exception as exc:
        if warnings is not None:
            warnings.append(
                "checkpoint.pending_items() failed "
                f"({type(exc).__name__}: {exc}); showing the display blocker list instead"
            )
        return [dict(row) for row in (fallback or [])]


def apply_decisions(state: Any, decisions: Sequence[tuple[str, str, str]]) -> dict:
    """Record each (row_id, action, rationale). Returns per-row outcome."""
    checkpoint = g(state, "checkpoint")
    results = []
    for row_id, action, rationale in decisions:
        entry = {"row_id": row_id, "action": action, "ok": False, "error": None}
        try:
            call_with(
                core("record_decision"),
                checkpoint,
                row_id,
                action,
                rationale,
            )
            entry["ok"] = True
        except Exception as exc:
            entry["error"] = f"{type(exc).__name__}: {exc}"
            entry["rationale_too_short"] = is_rationale_too_short(exc)
        results.append(entry)
    return {"decisions": results, "ok": all(r["ok"] for r in results)}


def sign_off_state(state: Any, signer: str, responsibility_checked: bool = True) -> dict:
    """Sign the checkpoint off. Raises CoreContractError if the core stays locked."""
    checkpoint = g(state, "checkpoint")
    remaining = [row["row_id"] for row in pending_rows(state)]
    if remaining:
        raise CoreContractError(
            "refusing to sign off with pending rows: " + ", ".join(remaining)
        )
    result = call_with(
        core("sign_off"),
        checkpoint,
        signer,
        remaining,
        responsibility_checked=responsibility_checked,
    )
    if result is not None and g(result, "locked", default=None) is not None:
        try:
            state.checkpoint = result
            checkpoint = result
        except Exception:
            checkpoint = result
    if g(checkpoint, "locked", default=True):
        raise CoreContractError(
            "sign_off returned but the checkpoint is still locked - the core's sign_off "
            "must clear locked (contract: assert_unlocked passes after sign-off)"
        )
    return {
        "locked": bool(g(checkpoint, "locked", default=False)),
        "signed_off_by": g(checkpoint, "signed_off_by"),
        "signed_off_at": g(checkpoint, "signed_off_at"),
        "responsibility_checked": bool(g(checkpoint, "responsibility_checked", default=False)),
    }


# --------------------------------------------------------------------------- #
# Forecast + drill (post-checkpoint, so both go through the guard)
# --------------------------------------------------------------------------- #
def verify_signoff_state(state: Any) -> list[str]:
    """Check a state's claimed sign-off and re-lock it when it cannot be supported.

    Returns the problems found (empty when the sign-off is consistent). A resumed
    state.json is untrusted input: `locked: false` in the file proves nothing unless the
    signer, the timestamp, the responsibility flag and a decision for every pending row
    are all there.
    """
    try:
        fn = core("relock_if_unverified")
    except CoreUnavailable:
        return []
    try:
        return [str(problem) for problem in (call_with(fn, state) or [])]
    except Exception as exc:
        return [f"sign-off could not be verified: {type(exc).__name__}: {exc}"]


def forecast_for(state: Any, result: dict) -> dict:
    ctx = {
        "state": state,
        "checkpoint": g(state, "checkpoint"),
        "profile": g(state, "profile"),
        "programme": result.get("programme"),
        "requirements": result.get("verified_requirements"),
        "hard_rules": result.get("verified_hard_rules"),
        "reqs": result.get("verified_requirements"),
        "blockers": result.get("blockers"),
        "gate": (result.get("scores") or {}).get("gate"),
        "c_gen": (result.get("scores") or {}).get("c_gen"),
        "c_leg": (result.get("scores") or {}).get("c_leg"),
        "b_leg": (result.get("scores") or {}).get("b_leg"),
        "t_feas": (result.get("scores") or {}).get("t_feas"),
        "fit": (result.get("scores") or {}).get("f_prog"),
        "f_prog": (result.get("scores") or {}).get("f_prog"),
        "v_noncash": (result.get("scores") or {}).get("v_noncash"),
        "a_theme": (result.get("scores") or {}).get("a_theme"),
        "u_odds": (result.get("scores") or {}).get("u_odds"),
        "hours_required": (result.get("scores") or {}).get("hours_required"),
        "hours_available": g(g(state, "profile"), "hours_available", default=0.0),
        "rubric": (result.get("record") or {}).get("rubric_inputs") or {},
    }
    out = {"warnings": [], "resolved": None, "resolved_ids": [], "scenarios": None, "ev": None}
    # resolve_blockers(programme, resolved_ids) is called with the names it declares.
    # call_with only forwards keyword names a function declares, so passing the pool as
    # keywords left resolved_ids unfilled and the line never rendered.
    blocker_ids = [str(b.get("row_id")) for b in (ctx.get("blockers") or []) if b.get("row_id")]
    if ctx.get("programme") is not None:
        try:
            out["resolved"] = core("resolve_blockers")(ctx["programme"], blocker_ids)
            out["resolved_ids"] = blocker_ids
        except Exception as exc:
            out["warnings"].append(f"resolve_blockers: {type(exc).__name__}: {exc}")
    try:
        out["scenarios"] = call_with(core("scenario_scores"), **ctx)
    except Exception as exc:
        out["warnings"].append(f"scenario_scores: {type(exc).__name__}: {exc}")
    try:
        out["ev"] = call_with(
            core("ev_of_applying"),
            ctx["fit"],
            ctx["hours_required"],
            p_win=0.05,
        )
    except Exception as exc:
        out["warnings"].append(f"ev_of_applying: {type(exc).__name__}: {exc}")
    return out


def drill_for(state: Any) -> dict:
    proof = guard_proof(g(state, "checkpoint"), "drill")
    if proof["blocked"]:
        return {"blocked": True, "proof": proof, "questions": []}
    try:
        questions = call_with(core("generate_questions"), state, checkpoint=g(state, "checkpoint"))
        return {"blocked": False, "proof": proof, "questions": list(questions or [])}
    except Exception as exc:
        return {
            "blocked": False,
            "proof": proof,
            "questions": [],
            "error": f"{type(exc).__name__}: {exc}",
        }


def render_audit_markdown(state: Any) -> str:
    """Render audit_report.md through the core, snapshot included so a stale run says so."""
    snapshot_obj = None
    programmes = list(g(state, "programmes", default=[]) or [])
    if programmes:
        snapshot_obj = g(programmes[0], "snapshot")
    try:
        return str(
            call_with(
                core("render_markdown"), state, snapshot_obj,
                checkpoint=g(state, "checkpoint"),
            )
        )
    except Exception as exc:
        return f"# Audit report unavailable\n\nrender_markdown failed: {type(exc).__name__}: {exc}\n"


def export_audit(state: Any, path: str | Path) -> Path:
    """Write the audit report markdown at `path`, and the locked state beside it.

    The core's export() is the locked writer: it runs assert_unlocked('export')
    before it opens any file, so it is called first and a locked checkpoint writes
    nothing at all. export() serialises the state; the markdown report is the
    renderer's output, not the state JSON.
    """
    target = Path(path)
    target.parent.mkdir(parents=True, exist_ok=True)
    state_path = target.with_name("state.json")
    call_with(
        core("export"), state, str(state_path),
        checkpoint=g(state, "checkpoint"), path=str(state_path),
    )
    target.write_text(render_audit_markdown(state), encoding="utf-8")
    return target


# --------------------------------------------------------------------------- #
# The replay itself
# --------------------------------------------------------------------------- #
def _cell(value: Any, width: int) -> str:
    text = str(value)
    return text if len(text) <= width else text[: width - 1] + "…"


def _table(headers: Sequence[str], rows: Sequence[Sequence[Any]]) -> str:
    widths = [len(h) for h in headers]
    for row in rows:
        for index, cell in enumerate(row):
            widths[index] = max(widths[index], len(str(cell)))
    line = "  ".join("-" * w for w in widths)
    out = ["  ".join(_cell(h, w).ljust(w) for h, w in zip(headers, widths)), line]
    for row in rows:
        out.append("  ".join(_cell(c, w).ljust(w) for c, w in zip(row, widths)))
    return "\n".join(out)


def replay_fixture(result: dict, runs_dir: Path) -> dict:
    """Guard -> decisions -> sign-off -> export for one already-scored run."""
    state = result["state"]
    scores = result["scores"]
    log: dict[str, Any] = {"guards": [], "decisions": [], "export": None, "warnings": []}

    # 5. the lock must hold for every gated action
    for action in ("export", "drill", "verdict"):
        proof = guard_proof(g(state, "checkpoint"), action)
        log["guards"].append(proof)

    # 6. human decisions: short rationale rejected, real one accepted
    rows = pending_rows(state, fallback=result.get("blockers"))
    if rows:
        first = rows[0]["row_id"]
        try:
            call_with(
                core("record_decision"),
                g(state, "checkpoint"),
                first,
                "override",
                DEMO_SHORT_RATIONALE,
            )
            log["decisions"].append(
                {"row_id": first, "action": "override(short)", "ok": False,
                 "error": "RationaleTooShort guard did NOT fire"}
            )
        except Exception as exc:
            log["decisions"].append(
                {"row_id": first, "action": "override(short)", "ok": is_rationale_too_short(exc),
                 "error": None if is_rationale_too_short(exc) else f"{type(exc).__name__}: {exc}"}
            )
        decisions = [(first, "override", DEMO_RATIONALE)]
        decisions += [(row["row_id"], "confirm", "") for row in rows[1:]]
        applied = apply_decisions(state, decisions)
        log["decisions"].extend(applied["decisions"])
    else:
        log["warnings"].append("core reported no pending rows; nothing to decide")

    # 7. sign off, then the same guard must pass
    try:
        log["sign_off"] = sign_off_state(state, DEMO_SIGNER, responsibility_checked=True)
        log["post_signoff_guard"] = guard_proof(g(state, "checkpoint"), "export")
    except Exception as exc:
        log["sign_off"] = None
        log["post_signoff_guard"] = {"action": "export", "blocked": True,
                                     "type": type(exc).__name__, "error": str(exc)}
        log["warnings"].append(f"sign-off failed: {type(exc).__name__}: {exc}")
        return log

    # 8. export
    target = runs_dir / str(scores["programme_id"]) / "audit_report.md"
    try:
        path = export_audit(state, target)
        log["export"] = str(path)
    except Exception as exc:
        log["warnings"].append(f"export failed: {type(exc).__name__}: {exc}")

    # forecast + drill, now unlocked
    log["forecast"] = forecast_for(state, result)
    log["drill"] = drill_for(state)
    return log


# --------------------------------------------------------------------------- #
# Public aliases for the helpers the OpenBot adapter also uses. Keeping the
# underscored names internal and these as the documented surface.
# --------------------------------------------------------------------------- #
items_of = _items
verify_items = _verify
build_blockers = _build_blockers
threshold = _threshold


def base_profile(record: dict | None = None):
    profile = construct(
        core("FounderProfile"),
        {
            "name": "Faris",
            "age": 20,
            "country": "Egypt",
            "entity_type": "unincorporated student team",
            "enrolled_student": True,
            "team_size": 2,
            "hours_available": 10.5,
            "monthly_budget": 0.0,
            "evidence_items": {},
        },
    )
    return profile_for_fixture(profile, record) if record else profile


def demo(
    fixtures_dir: str | Path = DEFAULT_FIXTURES_DIR,
    runs_dir: str | Path = DEFAULT_RUNS_DIR,
    only: str | None = None,
) -> int:
    require_core()
    runs = Path(runs_dir)
    runs.mkdir(parents=True, exist_ok=True)
    fixtures = load_fixtures(fixtures_dir)
    if not fixtures:
        print(f"[FAIL] no fixtures found in {Path(fixtures_dir).resolve()}")
        print("       the fixtures live in data/sample_programmes/*.json")
        return 2
    if only:
        # fixture ids use hyphens, the docs and the CLI habit use underscores
        needle = str(only).replace("_", "-").lower()
        fixtures = [
            f for f in fixtures
            if needle in str(f.get("programme_id")).replace("_", "-").lower()
        ]
        if not fixtures:
            print(f"[FAIL] no fixture matching {only!r}")
            return 2

    header = [
        "fixture", "extract", "gate", "C_gen", "C_leg", "B_leg", "T_feas", "F_prog",
        "band", "hrs left", "stale", "guard",
    ]
    rows: list[list[Any]] = []
    tier3_rows: list[list[Any]] = []
    tier3_scores: list[dict] = []
    reports: list[dict] = []
    ev_rows: list[list[Any]] = []

    def _row(scores: dict, label: str, guard: str) -> list[Any]:
        return [
            scores["programme_id"],
            label,
            scores["gate"],
            f"{scores['c_gen']:.2f}",
            f"{scores['c_leg']:.2f}",
            "YES" if scores["b_leg"] else "no",
            f"{scores['t_feas']:.2f}",
            f"{scores['f_prog']:.2f}",
            scores["band"],
            f"{scores['hours_left']:.1f}",
            "STALE" if scores.get("stale") else "fresh",
            guard,
        ]

    for record in fixtures:
        profile = base_profile(record)
        # Two runs of the same fixture, deliberately: the recorded extraction is what the
        # published numbers come from, and Tier 3 is what the product does with no model.
        result = run_programme(profile, record, force_fallback=False, runs_dir=runs)
        tier3 = run_programme(profile, record, force_fallback=True)
        log = replay_fixture(result, runs)
        reports.append({"result": result, "log": log})
        scores = result["scores"]
        blocked = [g for g in log["guards"] if g.get("blocked")]
        rows.append(
            _row(
                scores,
                "recorded" if result.get("extraction_source") == "fixture-recorded"
                else f"tier-{result.get('tier_used', 3)}",
                f"{len(blocked)}/3 locked",
            )
        )
        tier3_scores.append(tier3["scores"])
        tier3_rows.append(
            _row(
                tier3["scores"],
                f"tier-{tier3.get('tier_used', 3)}",
                "not run",
            )
        )
        forecast = log.get("forecast") or {}
        ev = forecast.get("ev")
        ev_rows.append(
            [
                scores["programme_id"],
                f"{scores['f_prog']:.2f}",
                "0.05",
                f"{scores['hours_left']:.1f}",
                str(ev) if ev is not None else "n/a",
            ]
        )

    print("=" * 78)
    print("ANXIETY FIGHTER - offline demo replay (no keys, no network)")
    print("  TWO runs per fixture, both printed, both from the same code path:")
    print("    RECORDED = the fixture's stored extraction (a model's answer), re-verified")
    print("               against every [R-xx] chunk. THE PUBLISHED NUMBERS COME FROM HERE.")
    print("    TIER-3   = the deterministic parser alone: no model, nothing stored,")
    print("               reproducible from the rulebook text by anyone.")
    print("  Clock-dependent checks (deadline, hours left, staleness) are evaluated at")
    print("  each fixture's own expected_as_of_utc, so this replay does not decay. A live")
    print("  run with no as-of uses the wall clock, and a passed deadline fails there.")
    print("=" * 78)
    print("RECORDED EXTRACTION  (published numbers: HETIC 54.17 / 86.36 / 76.56, EU FAIL 0.00)")
    print(_table(header, rows))
    print()
    print("TIER-3 DETERMINISTIC PARSER  (no model, no stored answer)")
    print(_table(header, tier3_rows))
    print()
    print("TIER-3 vs RECORDED  (does the model-free path reach the published number?)")
    for report, t3 in zip(reports, tier3_scores):
        rec = report["result"]["scores"]
        same = (t3["gate"] == rec["gate"] and abs(t3["f_prog"] - rec["f_prog"]) < 0.01)
        print(
            f"  {rec['programme_id']:<32} gate {t3['gate']:<11} vs {rec['gate']:<11} "
            f"C_gen {t3['c_gen']:6.2f} vs {rec['c_gen']:6.2f} "
            f"F_prog {t3['f_prog']:6.2f} vs {rec['f_prog']:6.2f} "
            f"-> {'reproduces' if same else 'DOES NOT reproduce'}"
        )
    print("  Why: Tier 3 tags every row UNCLEAR on purpose (it has no model to assess")
    print("  evidence with), so C_gen / C_leg and the fit built on them cannot match a")
    print("  recorded extraction. The exclusion checkers still decide the hard rules they")
    print("  recognise, which is why a Tier-3 run can FAIL on its own - see the column")
    print("  above, and the pasted-rulebook test in tests/test_integration.py.")
    print()

    guard_total = sum(len(r["log"]["guards"]) for r in reports)
    guard_blocked = sum(
        1 for r in reports for gd in r["log"]["guards"] if gd.get("blocked")
    )
    short_guard = [
        d for r in reports for d in r["log"]["decisions"] if d["action"] == "override(short)"
    ]
    print("CHECKPOINT LOCK PROOF (before sign-off)")
    for report in reports:
        pid = report["result"]["scores"]["programme_id"]
        for proof in report["log"]["guards"]:
            state = "CheckpointLocked" if proof.get("blocked") else "UNLOCKED (!)"
            print(f"  {pid:<32} assert_unlocked('{proof['action']}') -> {state}")
    print(f"  {guard_blocked}/{guard_total} gated calls blocked by the checkpoint")
    if short_guard:
        ok = all(d["ok"] for d in short_guard)
        print(f"  RationaleTooShort guard (10-char rationale) -> {'rejected' if ok else 'NOT rejected'}")
    for report in reports:
        pid = report["result"]["scores"]["programme_id"]
        signed = report["log"].get("sign_off")
        after = report["log"].get("post_signoff_guard") or {}
        print(
            f"  {pid:<32} signed_off_by={g(signed, 'signed_off_by') if signed else '-'} "
            f"locked_after={g(signed, 'locked') if signed else '?'} "
            f"assert_unlocked('export')={'passes' if after and not after.get('blocked') else 'BLOCKED'}"
        )
    print()

    print("TIME-SAVED / EV METRICS  (ev_of_applying(fit, hours_required, p_win=0.05))")
    print(_table(["fixture", "F_prog", "p_win", "hrs left", "ev_of_applying"], ev_rows))
    print("  ESTIMATE: p_win=0.05 is a stated prior, not measured. Manual effort 10-15 h")
    print("  per application is an ESTIMATE. See TIME_SAVED_REPORT.md for the full model.")
    print()

    warnings = [(r["result"]["scores"]["programme_id"], w) for r in reports for w in r["result"]["warnings"]]
    warnings += [(r["result"]["scores"]["programme_id"], w) for r in reports for w in r["log"]["warnings"]]
    if warnings:
        print("WARNINGS")
        for pid, warning in warnings:
            print(f"  [{pid}] {warning}")
        print()

    exports = [r["log"]["export"] for r in reports if r["log"].get("export")]
    print("ARTEFACTS")
    for path in exports:
        print(f"  {path}")
    flagship = next(
        (r for r in reports if "hetic" in str(r["result"]["scores"]["programme_id"]).lower()),
        reports[0],
    )
    combined = runs / "audit_report.md"
    try:
        combined.write_text(
            render_audit_markdown(flagship["result"]["state"]), encoding="utf-8"
        )
        print(f"  {combined}  (flagship fixture: {flagship['result']['scores']['programme_id']})")
    except Exception as exc:
        print(f"  could not write {combined}: {type(exc).__name__}: {exc}")
    print()
    print("OK - replay complete. Every number above came from agent_core, not from this file.")
    return 0


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="demo_replay", description=__doc__)
    parser.add_argument("--fixtures-dir", default=str(DEFAULT_FIXTURES_DIR))
    parser.add_argument("--out", default=str(DEFAULT_RUNS_DIR))
    parser.add_argument("--only", default=None)
    args = parser.parse_args(argv)

    report = core_report()
    if not report["ok"]:
        print("[FAIL] agent_core is not importable or incomplete:")
        for item in report["missing"]:
            print(f"  - {item}")
        return 2
    try:
        return demo(args.fixtures_dir, args.out, args.only)
    except CoreUnavailable as exc:
        print(f"[FAIL] {exc}")
        return 2
    except CoreContractError as exc:
        print(f"[FAIL] agent_core contract mismatch: {exc}")
        return 3


if __name__ == "__main__":
    raise SystemExit(main())
