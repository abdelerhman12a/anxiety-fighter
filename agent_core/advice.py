"""An optional go / no-go suggestion the founder owns. Advice, never a verdict.

The founder turns this on. It is built only from numbers he can see on the same page:
the audit's eligibility gate, the winning probability he set, and the expected value
that follows from his own cost and his own probabilities. It states each of the three
and what it said, so he can disagree with any one of them, and the sentence it prints
always ends by handing the decision back to him.

It is deliberately not a gated action and it unlocks nothing. The human checkpoint
stays the only thing that unlocks a verdict, a drill or an export.
"""
from __future__ import annotations

from typing import Any, Dict, Mapping, Optional

GO = "go"
NO_GO = "no go"
NOT_SETTLED = "not settled"

ADVICE_BASIS = ("built from your own numbers, and it is advice, not a verdict: the "
                "decision stays yours and nothing is unlocked by it")
DEFAULT_PROBABILITY_FLOOR = 0.10


def _eligibility_check(gate: str) -> Dict[str, Any]:
    label = str(gate or "").upper()
    if label == "FAIL":
        return {"key": "eligibility", "name": "Eligibility", "ok": False,
                "said": "a blocking rule is open: this application cannot win as it "
                        "stands"}
    if label == "CONDITIONAL":
        return {"key": "eligibility", "name": "Eligibility", "ok": None,
                "said": "no rule is failing, but some are unclear and a human has to "
                        "read them before this counts as eligible"}
    if label == "PASS":
        return {"key": "eligibility", "name": "Eligibility", "ok": True,
                "said": "every hard rule in the rulebook is met"}
    return {"key": "eligibility", "name": "Eligibility", "ok": None,
            "said": "the rulebook produced no readable rule, so eligibility was never "
                    "assessed"}


def go_no_go(forecast: Mapping[str, Any], gate: str,
             probability_floor: Optional[float] = DEFAULT_PROBABILITY_FLOOR,
             currency: str = "") -> Dict[str, Any]:
    """Three checks, what each said, and a suggestion that hands the call back."""
    money = f" {currency}".rstrip() if currency else ""
    floor = float(probability_floor if probability_floor is not None
                  else DEFAULT_PROBABILITY_FLOOR)
    if floor > 1.0:
        floor = floor / 100.0
    floor = max(0.0, min(1.0, floor))

    checks = [_eligibility_check(gate)]

    outcomes = list(forecast.get("outcomes") or [])
    win = next((row for row in outcomes if row.get("key") == "win"), {})
    probability = win.get("probability")
    if probability is None:
        checks.append({"key": "probability", "name": "Your probability", "ok": None,
                       "said": "you have not given the winning case a probability yet"})
    else:
        probability = float(probability)
        checks.append({
            "key": "probability", "name": "Your probability",
            "ok": probability >= floor,
            "said": (f"{probability * 100:.1f}% against the {floor * 100:.0f}% floor you "
                     f"set, so it is "
                     + ("at or above it" if probability >= floor else "below it"))})

    expected = forecast.get("expected_value")
    if expected is None:
        checks.append({"key": "expected_value", "name": "Expected value", "ok": None,
                       "said": "the expected value is blocked: it needs the award "
                               "amount and the cost total"})
    else:
        expected = float(expected)
        checks.append({
            "key": "expected_value", "name": "Expected value", "ok": expected > 0,
            "said": (f"{expected:,.2f}{money}, which is "
                     + ("positive" if expected > 0 else "not positive"))})

    verdicts = [check["ok"] for check in checks]
    if any(value is False for value in verdicts):
        suggestion = NO_GO
        line = ("on these three, this does not look like a go yet, and the decision "
                "is yours")
    elif all(value is True for value in verdicts):
        suggestion = GO
        line = "on these three, this looks like a go, and the decision is yours"
    else:
        suggestion = NOT_SETTLED
        line = ("on these three, the answer is not settled yet, and the decision is "
                "yours")

    return {
        "checks": checks,
        "suggestion": suggestion,
        "line": line,
        "probability_floor": floor,
        "basis": ADVICE_BASIS,
        "unlocks_nothing": True,
    }


def render_markdown(advice: Mapping[str, Any], programme_name: str = "") -> str:
    """The suggestion as a page, so it can travel with the other exports."""
    lines = ["# Go / no-go suggestion"
             + (f" - {programme_name}" if programme_name else ""), ""]
    for check in advice.get("checks") or []:
        mark = {True: "yes", False: "no", None: "not settled"}.get(check.get("ok"))
        lines.append(f"- **{check.get('name')}**: {check.get('said')} ({mark})")
    lines += ["", f"**{advice.get('line', '')}**", "",
              f"> {advice.get('basis', '')}", ""]
    return "\n".join(lines)
