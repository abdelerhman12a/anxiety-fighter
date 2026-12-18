"""What it costs the founder to apply, itemised, with the arithmetic shown.

This is cost, not price. The founder enters what he expects to spend: his own hours
at a rate he chooses, an application or registration fee, travel, and any line of his
own. Every line is editable, every amount shows its formula, and the total is the sum
of the lines on the page.

A blank line is not a zero: a line whose inputs are missing is reported as blocked and
named. The share of the award is shown only when an award amount is known.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, Dict, List, Mapping, Optional, Sequence

from . import economics

INPUTS: Sequence[Dict[str, Any]] = (
    {"key": "hours_to_apply", "label": "Hours you expect to spend applying",
     "unit": "hours", "step": 1.0, "example": 20.0},
    {"key": "hourly_rate", "label": "What your hour is worth to you",
     "unit": "per hour", "step": 1.0, "example": 15.0},
    {"key": "application_fee", "label": "Application or registration fee",
     "unit": "one off", "step": 10.0, "example": 0.0},
    {"key": "travel_cost", "label": "Travel to a pitch, bootcamp or interview",
     "unit": "one off", "step": 10.0, "example": 0.0},
)
INPUT_KEYS = tuple(str(spec["key"]) for spec in INPUTS)
INPUT_LABELS = {str(spec["key"]): str(spec["label"]) for spec in INPUTS}

#: A cost that only lands if he wins: reporting, admin, closeout. It is never part of
#: the cost to apply, and it is only ever subtracted from the winning outcome.
COMPLIANCE_INPUT: Dict[str, Any] = {
    "key": "compliance_cost",
    "label": "Reporting and admin you only pay if you win",
    "unit": "one off", "step": 10.0, "example": 0.0}

BASIS = "your own estimate"


@dataclass
class CostLine:
    key: str
    label: str
    quantity: Optional[float]
    unit_cost: Optional[float]
    amount: Optional[float]
    formula: str
    status: str = "computed"
    missing: List[str] = field(default_factory=list)
    note: str = ""
    editable: bool = True
    basis: str = BASIS
    only_on_win: bool = False

    def to_dict(self) -> Dict[str, Any]:
        return {"key": self.key, "label": self.label, "quantity": self.quantity,
                "unit_cost": self.unit_cost, "amount": self.amount,
                "formula": self.formula, "status": self.status,
                "missing": list(self.missing), "note": self.note,
                "editable": bool(self.editable), "basis": self.basis,
                "only_on_win": bool(self.only_on_win)}


def parse_extra_lines(text: str) -> List[Dict[str, Any]]:
    """Extra lines typed as `label = amount`, one per line. Junk raises ValueError."""
    out: List[Dict[str, Any]] = []
    for raw in str(text or "").splitlines():
        line = raw.strip()
        if not line:
            continue
        if "=" not in line:
            raise ValueError(f"write an extra cost as 'label = amount', got {line!r}")
        label, _, amount_text = line.partition("=")
        label = label.strip()
        if not label:
            raise ValueError(f"the extra cost {line!r} has no label")
        amount = economics.parse_number(amount_text.strip(), label)
        if amount is None:
            raise ValueError(f"the extra cost {label!r} has no amount")
        out.append({"label": label, "amount": amount})
    return out


def compute(answers: Optional[Mapping[str, Any]] = None, currency: str = "",
            extra_lines: Optional[Sequence[Mapping[str, Any]]] = None,
            award_amount: Optional[float] = None) -> Dict[str, Any]:
    """Every cost line, the total, and the share of the award when it is known."""
    given = {str(k): v for k, v in (answers or {}).items()}
    money = f" {currency}".rstrip() if currency else ""

    def number(key: str) -> Optional[float]:
        return economics.parse_number(given.get(key), key)

    lines: List[CostLine] = []

    hours = number("hours_to_apply")
    rate = number("hourly_rate")
    if hours is None or rate is None:
        missing = [k for k in ("hours_to_apply", "hourly_rate")
                   if given.get(k) in (None, "")]
        lines.append(CostLine(
            key="hours", label="Your own hours", quantity=hours, unit_cost=rate,
            amount=None, formula="", status="blocked", missing=missing,
            note="needs the hours you expect to spend and what your hour is worth"))
    else:
        amount = round(hours * rate, 2)
        lines.append(CostLine(
            key="hours", label="Your own hours", quantity=hours, unit_cost=rate,
            amount=amount,
            formula=f"{hours:,.2f} h x {rate:,.2f}{money} = {amount:,.2f}{money}"))

    for key, label in (("application_fee", "Application or registration fee"),
                       ("travel_cost", "Travel to a pitch, bootcamp or interview")):
        amount = number(key)
        if amount is None:
            lines.append(CostLine(
                key=key, label=label, quantity=1.0, unit_cost=None, amount=0.0,
                formula="left blank: counted as nothing",
                status="blank",
                note="a blank line is not a guess: it is counted as nothing, and you "
                     "can fill it in"))
        else:
            lines.append(CostLine(
                key=key, label=label, quantity=1.0, unit_cost=amount, amount=amount,
                formula=f"{amount:,.2f}{money}"))

    compliance_amount = number(COMPLIANCE_INPUT["key"])
    if compliance_amount is None:
        lines.append(CostLine(
            key=COMPLIANCE_INPUT["key"], label=COMPLIANCE_INPUT["label"],
            quantity=1.0, unit_cost=None, amount=0.0,
            formula="left blank: nothing is counted unless you win something",
            status="blank", only_on_win=True,
            note="this line is only subtracted from the winning outcome, never from "
                 "the cost to apply"))
    else:
        lines.append(CostLine(
            key=COMPLIANCE_INPUT["key"], label=COMPLIANCE_INPUT["label"],
            quantity=1.0, unit_cost=compliance_amount, amount=compliance_amount,
            formula=f"{compliance_amount:,.2f}{money}, only if you win",
            only_on_win=True,
            note="counted in the winning outcome only"))

    for index, extra in enumerate(extra_lines or []):
        label = str(extra.get("label") or f"extra line {index + 1}")
        try:
            amount = economics.parse_number(extra.get("amount"), label)
        except ValueError:
            amount = None
        if amount is None:
            lines.append(CostLine(
                key=f"extra_{index}", label=label, quantity=None, unit_cost=None,
                amount=None, formula="", status="blocked", missing=[label],
                note="this line has no amount"))
        else:
            lines.append(CostLine(
                key=f"extra_{index}", label=label, quantity=1.0, unit_cost=amount,
                amount=amount, formula=f"{amount:,.2f}{money}"))

    total: Optional[float]
    apply_lines = [line for line in lines if not line.only_on_win]
    win_lines = [line for line in lines if line.only_on_win]
    blocked = [line for line in apply_lines if line.status == "blocked"]
    win_only_blocked = [line for line in win_lines if line.status == "blocked"]
    if blocked:
        total = None
        total_formula = "the total waits for the blocked line(s): " + ", ".join(
            line.label for line in blocked)
    else:
        total = round(sum(line.amount or 0.0 for line in apply_lines), 2)
        total_formula = " + ".join(f"{(line.amount or 0.0):,.2f}" for line in apply_lines)
        total_formula = f"{total_formula} = {total:,.2f}{money}"

    win_only_total: Optional[float]
    if win_only_blocked:
        win_only_total = None
        win_only_formula = "waits for: " + ", ".join(
            line.label for line in win_only_blocked)
    else:
        win_only_total = round(sum(line.amount or 0.0 for line in win_lines), 2)
        win_only_formula = (" + ".join(f"{(line.amount or 0.0):,.2f}"
                                       for line in win_lines)
                            + f" = {win_only_total:,.2f}{money}, only if you win")

    share = None
    share_formula = ""
    if total is not None and award_amount:
        share = round(total / float(award_amount) * 100.0, 2)
        share_formula = (f"{total:,.2f} / {float(award_amount):,.2f} x 100 = "
                         f"{share:,.2f}% of the award")

    return {
        "lines": [line.to_dict() for line in lines],
        "total": total,
        "total_formula": total_formula,
        "currency": currency,
        "blocked": [line.to_dict() for line in blocked],
        "share_of_award": share,
        "share_formula": share_formula,
        "win_only_total": win_only_total,
        "win_only_formula": win_only_formula,
        "win_only_blocked": [line.to_dict() for line in win_only_blocked],
        "award_amount": award_amount,
        "basis": BASIS,
        "note": ("Costs are your own estimates, editable line by line. Nothing here is "
                 "spent or committed by this tool."),
    }


def render_markdown(costs: Dict[str, Any], programme_name: str = "") -> str:
    """The cost sheet as a page."""
    currency = costs.get("currency") or ""
    lines = [f"# Cost to apply{' - ' + programme_name if programme_name else ''}", ""]
    lines += ["| Line | Amount | How it is worked out |", "| --- | --- | --- |"]
    for line in costs.get("lines", []):
        amount = ("blocked" if line["amount"] is None
                  else f"{line['amount']:,.2f} {currency}".strip())
        lines.append(f"| {line['label']} | {amount} | {line['formula'] or line['note']} |")
    lines.append("")
    total = costs.get("total")
    lines.append(f"- Total cost to apply: "
                 + ("blocked" if total is None
                    else f"{total:,.2f} {currency}".strip())
                 + f" ({costs.get('total_formula', '')})")
    if costs.get("win_only_total") is not None:
        lines.append(f"- Only if you win: {costs['win_only_total']:,.2f} {currency}"
                     .strip() + f" ({costs.get('win_only_formula', '')})")
    if costs.get("share_formula"):
        lines.append(f"- Share of the award: {costs['share_formula']}")
    lines += ["", f"> {costs.get('note', '')}", ""]
    return "\n".join(lines)
