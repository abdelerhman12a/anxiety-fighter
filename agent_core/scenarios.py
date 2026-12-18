"""Three named outcomes, each with a probability, a value, and one expected value.

Not one number: the founder's application can win, can slip to another round, or can
be rejected because of one specific defect. Each outcome carries:

* a probability he sets, with a starting value derived from the audit's own compliance
  figures and labelled as a default from his scores, never as a market statistic;
* a value in money, derived from the award and from his own cost sheet, with the
  formula shown;
* and, for the rejection case, the actual defect the audit found: the blocking rule,
  its [R-xx], and the sentence it comes from.

Everything recomputes from its inputs on every call. Change a probability, a cost
line, the award, or a compliance answer and the three outcomes and the expected value
move with it.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, Dict, List, Mapping, Optional, Sequence

from .models import Evidence

WIN = "win"
DELAYED = "delayed"
REJECTED = "rejected"

OUTCOMES: Sequence[Dict[str, str]] = (
    {"key": WIN, "label": "You win this grant",
     "note": "the award is paid and the cost is behind you"},
    {"key": DELAYED, "label": "Delayed, or missed this round",
     "note": "this round's cost is spent and the money is not in hand; the next round "
             "is another application with its own cost, not counted here"},
    {"key": REJECTED, "label": "Rejected everywhere, because of one defect",
     "note": "the defect named below is what would do it, and fixing it is the work"},
)

#: How much the audit's own gate discounts the chance of winning. A failed hard rule
#: is not a low chance, it is no chance: the application cannot win as it stands.
GATE_FACTOR = {"PASS": 1.0, "CONDITIONAL": 0.6, "NOT_ASSESSED": 0.3, "FAIL": 0.0}


@dataclass
class Outcome:
    key: str
    label: str
    probability: Optional[float]
    value: Optional[float]
    weighted: Optional[float]
    formula: str
    note: str = ""
    status: str = "computed"
    missing: List[str] = field(default_factory=list)

    def to_dict(self) -> Dict[str, Any]:
        return {"key": self.key, "label": self.label,
                "probability": self.probability, "value": self.value,
                "weighted": self.weighted, "formula": self.formula,
                "note": self.note, "status": self.status,
                "missing": list(self.missing)}


#: The starting constants the default probabilities are built from. They are this
#: tool's own invented starting points, not measured win rates, and the founder can
#: change every one of them.
DEFAULT_CONSTANTS: Dict[str, float] = {
    "win_floor": 0.05,
    "win_slope": 0.40,
    "reject_base": 0.25,
    "reject_slope": 0.50,
}
CONSTANT_LABELS: Dict[str, str] = {
    "win_floor": "Starting chance before any fit is counted",
    "win_slope": "How much compliance adds to that chance",
    "reject_base": "Chance of rejection when compliance is perfect",
    "reject_slope": "How much weak compliance adds to rejection",
}
#: Below this, a positive expected value rests on a long shot and says so.
LOW_PROBABILITY_FLOOR = 0.10


def _constants(constants: Optional[Mapping[str, Any]] = None) -> Dict[str, float]:
    """The founder's constants, falling back to the tool's own for anything absent."""
    out = dict(DEFAULT_CONSTANTS)
    for key in DEFAULT_CONSTANTS:
        raw = (constants or {}).get(key)
        if raw in (None, ""):
            continue
        try:
            value = float(str(raw).replace("%", "").strip())
        except (TypeError, ValueError):
            continue
        if value > 1.0:  # a percentage was typed
            value = value / 100.0
        out[key] = max(0.0, min(1.0, round(value, 4)))
    return out


def default_probabilities(gate: str, c_gen: float, c_leg: float,
                          constants: Optional[Mapping[str, Any]] = None) -> Dict[str, Any]:
    """A starting point from the audit's own numbers, with the formula that made it.

    p_win       = (0.05 + 0.40 x compliance) x gate factor
    p_rejected  = 0.25 + 0.50 x (1 - compliance), at least 0.90 when the gate failed
    p_delayed   = whatever is left, so the three always sum to 1

    compliance is the average of the two compliance scores the audit already
    published. This is a default from the founder's own scores, not a market rate.
    """
    constants = _constants(constants)
    compliance = round((float(c_gen) / 100.0 * 0.5) + (float(c_leg) / 100.0 * 0.5), 4)
    factor = GATE_FACTOR.get(str(gate).upper(), 0.3)
    win = round(max(0.0, min(0.60, constants["win_floor"]
                             + constants["win_slope"] * compliance)) * factor, 4)
    if str(gate).upper() == "FAIL":
        rejected = 0.90
    else:
        rejected = round(min(0.90, constants["reject_base"]
                             + constants["reject_slope"] * (1.0 - compliance)), 4)
    delayed = round(max(0.0, 1.0 - win - rejected), 4)
    total = win + delayed + rejected
    if total > 0 and abs(total - 1.0) > 1e-9:
        win, delayed, rejected = (round(win / total, 4), round(delayed / total, 4),
                                  round(rejected / total, 4))
    return {
        WIN: win, DELAYED: delayed, REJECTED: rejected,
        "formula": (f"compliance = (C_gen {float(c_gen):.2f} x 0.5 + C_leg "
                    f"{float(c_leg):.2f} x 0.5) / 100 = {compliance:.3f}; "
                    f"p_win = ({constants['win_floor']:.2f} + "
                    f"{constants['win_slope']:.2f} x {compliance:.3f}) x "
                    f"{factor:g} = {win:.3f}"),
        "constants": dict(constants),
        "basis": ("a default derived from your own audit scores, not a market "
                  "statistic: the 0.05 floor and the 0.40 slope are this tool's own "
                  "starting constants, not measured win rates, and a fit score is not "
                  "a probability - set your own numbers if you have better ones"),
    }


def _worst_defect(programme: Any, chunk_map: Mapping[str, str]) -> Optional[Dict[str, str]]:
    """The single row that would sink the application, worst first."""
    rules = list(getattr(programme, "hard_rules", []) or [])
    for rule in rules:
        if rule.satisfied is False:
            return {"row_id": str(rule.id), "quote_id": str(rule.quote_id),
                    "text": str(rule.text), "quote": str(chunk_map.get(rule.quote_id,
                                                                     rule.text)),
                    "reason": str(rule.unclear_reason or "not met"),
                    "kind": "hard rule"}
    for rule in rules:
        if rule.satisfied is None:
            return {"row_id": str(rule.id), "quote_id": str(rule.quote_id),
                    "text": str(rule.text), "quote": str(chunk_map.get(rule.quote_id,
                                                                     rule.text)),
                    "reason": str(rule.unclear_reason or "undecided"),
                    "kind": "hard rule"}
    weakest = None
    for req in list(getattr(programme, "requirements", []) or []):
        if req.evidence is Evidence.VERIFIED:
            continue
        score = float(req.weight) * (1.0 - float(req.evidence.value))
        if weakest is None or score > weakest[0]:
            weakest = (score, req)
    if weakest is not None:
        req = weakest[1]
        return {"row_id": str(req.id), "quote_id": str(req.quote_id),
                "text": str(req.text),
                "quote": str(chunk_map.get(req.quote_id, req.text)),
                "reason": f"evidence {req.evidence.name.lower()}",
                "kind": "requirement"}
    return None


def forecast(programme: Any, gate: str, c_gen: float, c_leg: float,
             award_amount: Optional[float] = None,
             cost_total: Optional[float] = None,
             probabilities: Optional[Mapping[str, Any]] = None,
             chunk_map: Optional[Mapping[str, str]] = None,
             currency: str = "",
             compliance_cost: Optional[float] = None,
             constants: Optional[Mapping[str, Any]] = None) -> Dict[str, Any]:
    """The three outcomes, their values, and the expected value across all three."""
    defaults = default_probabilities(gate, c_gen, c_leg, constants)
    chosen: Dict[str, Optional[float]] = {}
    missing: List[str] = []
    for spec in OUTCOMES:
        key = spec["key"]
        raw = (probabilities or {}).get(key)
        if raw in (None, ""):
            chosen[key] = float(defaults[key])
            continue
        try:
            value = float(str(raw).replace("%", "").strip())
        except ValueError:
            missing.append(key)
            chosen[key] = None
            continue
        if value > 1.0:
            value = value / 100.0
        chosen[key] = max(0.0, min(1.0, round(value, 4)))

    money = f" {currency}".rstrip() if currency else ""
    total_probability = (round(sum(value for value in chosen.values() if value is not None), 4)
                         if not missing else None)
    win_only = round(float(compliance_cost or 0.0), 2)
    values: Dict[str, Optional[float]] = {}
    if award_amount is not None and cost_total is not None:
        values[WIN] = round(float(award_amount) - float(cost_total) - win_only, 2)
        values[DELAYED] = round(-float(cost_total), 2)
        values[REJECTED] = round(-float(cost_total), 2)
    else:
        for key in (WIN, DELAYED, REJECTED):
            values[key] = None

    outcomes: List[Outcome] = []
    for spec in OUTCOMES:
        key = spec["key"]
        probability = chosen[key]
        value = values[key]
        note = spec["note"]
        formula = ""
        status = "computed"
        row_missing: List[str] = []
        if probability is None:
            status = "blocked"
            row_missing.append(key)
        if value is None:
            status = "blocked"
            row_missing += [k for k in ("award_amount", "cost_total")
                            if (award_amount is None if k == "award_amount"
                                else cost_total is None)]
            note += "; the value needs the award amount and the cost total"
        if probability is not None and value is not None:
            weighted = round(probability * value, 2)
            formula = (f"{probability:.3f} x {value:,.2f}{money} = "
                       f"{weighted:,.2f}{money}")
        else:
            weighted = None
            formula = ""
        if key == WIN and award_amount is not None and cost_total is not None:
            formula = (f"award {float(award_amount):,.2f} - cost "
                       f"{float(cost_total):,.2f}"
                       + (f" - only if you win {win_only:,.2f}" if win_only else "")
                       + f" = {value:,.2f}{money}"
                       + (f"; then {probability:.3f} x {value:,.2f} = {weighted:,.2f}{money}"
                          if weighted is not None else ""))
        outcomes.append(Outcome(key=key, label=spec["label"], probability=probability,
                                value=value, weighted=weighted, formula=formula,
                                note=note, status=status, missing=row_missing))

    expected = None
    if all(outcome.weighted is not None for outcome in outcomes):
        expected = round(sum(outcome.weighted for outcome in outcomes), 2)

    win_probability = chosen.get(WIN)
    warning = None
    if (expected is not None and expected > 0 and win_probability is not None
            and float(win_probability) < LOW_PROBABILITY_FLOOR):
        warning = (f"the expected value is positive, but it rests on a "
                   f"{float(win_probability) * 100:.1f}% chance, under the "
                   f"{LOW_PROBABILITY_FLOOR * 100:.0f}% floor: one application is far "
                   f"more likely to lose the cost than to win the award. The number "
                   f"stays as you set it; this is a note beside it, not a correction")

    defect = _worst_defect(programme, chunk_map or {})
    rejection = next(outcome for outcome in outcomes if outcome.key == REJECTED)
    if defect is None:
        rejection.note = ("no blocking defect was found in this audit, so the rejection "
                          "case here is about the field you are competing in, not about "
                          "the rulebook")
    else:
        rejection.note = (f"{defect['row_id']} [{defect['quote_id']}] "
                          f"({defect['kind']}): {defect['reason']} - "
                          f"\"{defect['quote']}\"")

    return {
        "outcomes": [outcome.to_dict() for outcome in outcomes],
        "expected_value": expected,
        "expected_formula": (" + ".join(
            f"({o.probability:.3f} x {o.value:,.2f})" for o in outcomes
            if o.probability is not None and o.value is not None)
            + (f" = {expected:,.2f}{money}" if expected is not None else "")),
        "probabilities_sum": total_probability,
        "probabilities_ok": (total_probability is not None
                             and abs(total_probability - 1.0) <= 0.005),
        "defaults": {key: defaults[key] for key in (WIN, DELAYED, REJECTED)},
        "default_formula": defaults["formula"],
        "default_basis": defaults["basis"],
        "defect": defect,
        "low_probability_warning": warning,
        "low_probability_floor": LOW_PROBABILITY_FLOOR,
        "constants": dict(defaults.get("constants") or DEFAULT_CONSTANTS),
        "compliance_cost": win_only,
        "award_amount": award_amount,
        "cost_total": cost_total,
        "currency": currency,
        "blocked": [outcome.to_dict() for outcome in outcomes
                    if outcome.status == "blocked"],
        "recommends_nothing": True,
    }


def render_markdown(forecast_view: Dict[str, Any], programme_name: str = "") -> str:
    """The three outcomes as a page."""
    money = f" {forecast_view.get('currency') or ''}".rstrip()
    lines = [f"# Outcomes{' - ' + programme_name if programme_name else ''}", ""]
    lines += ["| Outcome | Probability | Value | Probability x value |",
              "| --- | --- | --- | --- |"]
    for outcome in forecast_view.get("outcomes", []):
        probability = ("-" if outcome["probability"] is None
                       else f"{outcome['probability']:.3f}")
        value = ("-" if outcome["value"] is None
                 else f"{outcome['value']:,.2f}{money}")
        weighted = ("-" if outcome["weighted"] is None
                    else f"{outcome['weighted']:,.2f}{money}")
        lines.append(f"| {outcome['label']} | {probability} | {value} | {weighted} |")
    lines.append("")
    expected = forecast_view.get("expected_value")
    lines.append(f"- Expected value: "
                 + ("blocked" if expected is None else f"{expected:,.2f}{money}")
                 + f" ({forecast_view.get('expected_formula', '')})")
    lines.append(f"- Probabilities sum to {forecast_view.get('probabilities_sum')}")
    lines.append(f"- Starting point: {forecast_view.get('default_formula')}")
    lines.append(f"- {forecast_view.get('default_basis')}")
    for outcome in forecast_view.get("outcomes", []):
        lines.append(f"- {outcome['label']}: {outcome['note']}")
    lines += ["", "> The probabilities are yours. Nothing here recommends applying or "
              "not applying.", ""]
    return "\n".join(lines)
