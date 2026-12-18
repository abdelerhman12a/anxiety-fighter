"""Pure-Python scoring: E, C_gen, C_leg, B_leg, T_feas, F_prog and [F_low, F_high].

No stubs, no network, no randomness. Every number here is reproducible.
"""
from __future__ import annotations

from dataclasses import replace
from typing import Any, Dict, Iterable, List, Sequence, Tuple

from .models import Evidence, Gate, HardRule, Requirement

# Verified weights from the HETIC rubric.
W_C_GEN = 0.25
W_C_LEG = 0.20
W_V_NONCASH = 0.20
W_A_THEME = 0.15
W_T_FEAS = 0.10
W_U_ODDS = 0.10

CONDITIONAL_FACTOR = 0.7
AMBIGUOUS_SPREAD = 15.0

#: What the gate says when the rulebook produced no eligibility rule at all.
NOT_ASSESSED_REASON = (
    "the rulebook was read but no eligibility rules could be extracted, "
    "so this is not an assessment"
)
EMPTY_RULEBOOK_REASON = (
    "no rulebook text was available, so eligibility was not assessed"
)


def eligibility_gate(hard_rules: Sequence[HardRule]) -> Tuple[Gate, List[HardRule]]:
    """FAIL beats CONDITIONAL beats NOT_ASSESSED beats PASS.

    A gate over zero hard rules is NOT_ASSESSED, never PASS: a rulebook the parser
    cannot read yields no hard rules, and reading that as a pass is the worst failure
    this tool can produce. Every fixture has hard rules, so no published number moves.
    """
    rules = list(hard_rules or [])
    failing = [r for r in rules if r.satisfied is False]
    unclear = [r for r in rules if r.satisfied is None]
    if failing:
        return Gate.FAIL, failing
    if unclear:
        return Gate.CONDITIONAL, unclear
    if not rules:
        return Gate.NOT_ASSESSED, []
    return Gate.PASS, []


def gate_reason(gate: Gate, gate_rows: Sequence[HardRule], programme: Any = None) -> str:
    """One plain sentence a judge can read, for whatever the gate decided."""
    rows = list(gate_rows or [])
    label = str(getattr(gate, "value", gate))
    if label == "FAIL":
        ids = ", ".join(str(r.id) for r in rows)
        return f"{len(rows)} hard rule(s) are not met: {ids}"
    if label == "CONDITIONAL":
        ids = ", ".join(str(r.id) for r in rows)
        return (f"{len(rows)} hard rule(s) could not be assessed by a deterministic "
                f"checker: {ids}")
    if label == "NOT_ASSESSED":
        raw = str(getattr(programme, "raw_text", "") or "").strip()
        return NOT_ASSESSED_REASON if raw else EMPTY_RULEBOOK_REASON
    return ""


def _weighted_pct(reqs: Sequence[Requirement]) -> float:
    total = sum(float(r.weight) for r in reqs)
    if total <= 0:
        return 0.0
    earned = sum(float(r.weight) * float(r.evidence.value) for r in reqs)
    pct = earned / total * 100.0
    if pct != pct:  # NaN guard
        return 0.0
    return pct


def compliance_general(reqs: Sequence[Requirement]) -> Tuple[float, bool]:
    """Weighted general compliance percent, plus no_blocker flag. Empty -> (0.0, True)."""
    reqs = list(reqs or [])
    if not reqs:
        return 0.0, True
    no_blocker = not any(int(r.weight) == 3 and r.evidence.value < 1.0 for r in reqs)
    return _weighted_pct(reqs), no_blocker


def compliance_legal(reqs: Sequence[Requirement]) -> Tuple[float, bool]:
    """Weighted legal compliance percent, plus B_leg (weight-3 legal gap). Empty -> (0.0, False)."""
    reqs = list(reqs or [])
    if not reqs:
        return 0.0, False
    b_leg = any(int(r.weight) == 3 and r.evidence.value < 1.0 for r in reqs)
    return _weighted_pct(reqs), b_leg


def time_feasibility(hours_available: float, hours_required: float) -> float:
    """Percent of the required effort that fits in the available hours."""
    hours_available = max(0.0, float(hours_available))
    hours_required = float(hours_required)
    if hours_required <= 0:
        return 100.0
    return max(0.0, min(100.0, hours_available / hours_required * 100.0))


def programme_fit(gate: Gate, c_gen: float, c_leg: float, v_noncash: float,
                  a_theme: float, t_feas: float, u_odds: float) -> float:
    """0-100 fit score. FAIL is 0.0 outright; CONDITIONAL and NOT_ASSESSED keep 70%.

    NOT_ASSESSED is discounted like CONDITIONAL on purpose: a fit computed without any
    eligibility rule must never carry the full weighted sum.
    """
    label = str(getattr(gate, "value", gate))
    if gate is Gate.FAIL or label == "FAIL":
        return 0.0
    weighted = (W_C_GEN * float(c_gen) + W_C_LEG * float(c_leg)
                + W_V_NONCASH * float(v_noncash) + W_A_THEME * float(a_theme)
                + W_T_FEAS * float(t_feas) + W_U_ODDS * float(u_odds))
    if label in ("CONDITIONAL", "NOT_ASSESSED"):
        weighted *= CONDITIONAL_FACTOR
    return round(weighted, 2)


def _substituted(reqs: Sequence[Requirement], mode: str) -> List[Requirement]:
    out: List[Requirement] = []
    for r in reqs or []:
        evidence = r.evidence
        if evidence is Evidence.UNCLEAR:
            evidence = Evidence.MISSING if mode == "low" else Evidence.VERIFIED
        out.append(replace(r, evidence=evidence))
    return out


def confidence_band(reqs: Sequence[Requirement], hard_rules: Sequence[HardRule],
                    **kwargs: Any) -> Tuple[float, float]:
    """[F_low, F_high]: every UNCLEAR rule counted as 0.0 vs as 1.0."""
    gate = kwargs.get("gate", Gate.PASS)
    rubric = {k: kwargs.get(k, 0.0) for k in
              ("v_noncash", "a_theme", "t_feas", "u_odds")}

    low_gate, _ = eligibility_gate(
        [replace(h, satisfied=False, unclear_reason=h.unclear_reason or "UNCLEAR")
         if h.satisfied is None else h for h in (hard_rules or [])])
    high_gate, _ = eligibility_gate(
        [replace(h, satisfied=True) if h.satisfied is None else h
         for h in (hard_rules or [])])

    lows = _substituted(reqs, "low")
    highs = _substituted(reqs, "high")
    cg_lo, _ = compliance_general([r for r in lows if r.kind == "general"])
    cl_lo, _ = compliance_legal([r for r in lows if r.kind == "legal"])
    cg_hi, _ = compliance_general([r for r in highs if r.kind == "general"])
    cl_hi, _ = compliance_legal([r for r in highs if r.kind == "legal"])

    low = programme_fit(low_gate, cg_lo, cl_lo, rubric["v_noncash"],
                        rubric["a_theme"], rubric["t_feas"], rubric["u_odds"])
    high = programme_fit(high_gate, cg_hi, cl_hi, rubric["v_noncash"],
                         rubric["a_theme"], rubric["t_feas"], rubric["u_odds"])
    if low > high:
        low, high = high, low
    return round(low, 2), round(high, 2)


def band_interpretation(low: float, high: float) -> str:
    if float(high) - float(low) > AMBIGUOUS_SPREAD:
        return "AMBIGUOUS: human must resolve the flagged rules"
    return "STABLE"


def evaluate(profile: Any, programme: Any) -> Dict[str, Any]:
    """Run the full scorecard for one programme against one founder profile."""
    reqs = list(getattr(programme, "requirements", []) or [])
    hard = list(getattr(programme, "hard_rules", []) or [])
    general = [r for r in reqs if r.kind == "general"]
    legal = [r for r in reqs if r.kind == "legal"]

    gate, gate_rows = eligibility_gate(hard)
    c_gen, gen_no_blocker = compliance_general(general)
    c_leg, b_leg = compliance_legal(legal)

    rubric = dict(getattr(programme, "rubric_inputs", {}) or {})
    hours_required = float(rubric.get("hours_required", 0.0))
    hours_available = float(getattr(profile, "hours_available", 0.0))
    t_feas = time_feasibility(hours_available, hours_required)
    v_noncash = float(rubric.get("v_noncash", 0.0))
    a_theme = float(rubric.get("a_theme", 0.0))
    u_odds = float(rubric.get("u_odds", 0.0))

    fit = programme_fit(gate, c_gen, c_leg, v_noncash, a_theme, t_feas, u_odds)
    low, high = confidence_band(
        reqs, hard, gate=gate, v_noncash=v_noncash, a_theme=a_theme,
        t_feas=t_feas, u_odds=u_odds)

    return {
        "programme_id": getattr(programme, "programme_id", ""),
        "E": gate.value,
        "gate_rows": [r.id for r in gate_rows],
        "gate_reason": gate_reason(gate, gate_rows, programme),
        "assessed": gate is not Gate.NOT_ASSESSED,
        "C_gen": round(c_gen, 2),
        "C_leg": round(c_leg, 2),
        "B_leg": bool(b_leg),
        "gen_no_blocker": bool(gen_no_blocker),
        "T_feas": round(t_feas, 2),
        "F_prog": fit,
        "F_low": low,
        "F_high": high,
        "band": band_interpretation(low, high),
        "rubric_inputs": rubric,
    }
