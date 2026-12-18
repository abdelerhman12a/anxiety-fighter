"""Arithmetic on the founder's own numbers, and the fund's stated thresholds.

The business-model interview collects four numbers from the founder: what one
customer pays, how many pay, what it costs to serve one, and the fixed monthly
cost. This module turns those into the figures a funder reads: contribution per
unit, contribution margin, monthly and annual projection, and the break-even
number of customers.

Three rules hold throughout:

* every figure shows the formula that produced it, with the numbers substituted;
* every figure is labelled the founder's assumption, never a market fact;
* a missing input blocks the calculation and names the input. Nothing is filled in.

`criteria_checks` then puts the founder's computed number beside any rule in the
rulebook that states a revenue, customer or timeline requirement, and says whether
it clears, quoting the rule.
"""
from __future__ import annotations

import math
import re
from dataclasses import dataclass, field
from typing import Any, Dict, List, Mapping, Optional, Sequence

from .budget import MONEY_RE, _chunks

BASIS = "founder's assumption"

#: The four numbers the interview asks for. `example` is only ever shown as a hint
#: in the panel, never used as a value.
INPUTS: Sequence[Dict[str, Any]] = (
    {"key": "unit_price", "label": "What one customer pays, per month",
     "unit": "per month", "step": 10.0, "example": 1200.0},
    {"key": "units_per_month", "label": "Paying customers per month",
     "unit": "customers", "step": 1.0, "example": 3.0},
    {"key": "cost_per_unit", "label": "Cost to serve one customer, per month",
     "unit": "per month", "step": 10.0, "example": 300.0},
    {"key": "fixed_monthly_cost", "label": "Fixed cost per month (rent, tools, salaries)",
     "unit": "per month", "step": 10.0, "example": 500.0},
)
INPUT_KEYS = tuple(str(spec["key"]) for spec in INPUTS)
INPUT_LABELS = {str(spec["key"]): str(spec["label"]) for spec in INPUTS}

_REVENUE_RE = re.compile(r"\brevenue|turnover|sales of|income of|billings\b", re.I)
_CUSTOMER_RE = re.compile(r"paying customer|paying user|subscriber|\bcustomers\b", re.I)
_TIMELINE_RE = re.compile(r"within\s+(\d{1,2})\s*(month|year)s?|by month\s+(\d{1,2})", re.I)
_CUSTOMER_COUNT_RE = re.compile(
    r"(?:at least|minimum(?: of)?|no fewer than|more than)\s+(\d{1,6})\s+"
    r"(?:paying\s+)?(?:customers|users|subscribers)", re.I)
_SUSTAIN_RE = re.compile(r"continue after|after the programme|sustain|self-?sustain|"
                         r"business model|recurring", re.I)
_ANNUAL_RE = re.compile(r"annual|per year|a year|yearly|p\.a\.", re.I)
_MONTHLY_RE = re.compile(r"per month|a month|monthly", re.I)


def _fmt(value: Optional[float], places: int = 2) -> str:
    if value is None:
        return "-"
    return f"{value:,.{places}f}"


def parse_number(value: Any, key: str = "value") -> Optional[float]:
    """A founder-typed number, or None when empty. Raises ValueError on junk."""
    if value is None:
        return None
    if isinstance(value, (int, float)) and not isinstance(value, bool):
        number = float(value)
    else:
        text = str(value).strip().replace(",", "").replace(" ", "")
        if not text:
            return None
        try:
            number = float(text)
        except ValueError as exc:
            raise ValueError(
                f"{INPUT_LABELS.get(key, key)} must be a number, got {value!r}") from exc
    if number < 0:
        raise ValueError(
            f"{INPUT_LABELS.get(key, key)} cannot be negative ({value!r})")
    return number


def read_inputs(answers: Mapping[str, Any]) -> Dict[str, Optional[float]]:
    """The four inputs as numbers (None where the founder has not answered)."""
    out: Dict[str, Optional[float]] = {}
    for key in INPUT_KEYS:
        out[key] = parse_number((answers or {}).get(key), key)
    return out


@dataclass
class Figure:
    """One computed number, with the formula that produced it."""

    key: str
    label: str
    value: Optional[float]
    unit: str
    formula: str
    inputs: List[str] = field(default_factory=list)
    status: str = "computed"
    missing: List[str] = field(default_factory=list)
    reason: str = ""
    basis: str = BASIS

    def to_dict(self) -> Dict[str, Any]:
        return {"key": self.key, "label": self.label,
                "value": None if self.value is None else round(float(self.value), 4),
                "unit": self.unit, "formula": self.formula,
                "inputs": list(self.inputs), "status": self.status,
                "missing": list(self.missing), "reason": self.reason,
                "basis": self.basis}


def _blocked(key: str, label: str, missing: Sequence[str], reason: str,
             unit: str = "", inputs: Sequence[str] = ()) -> Figure:
    return Figure(key=key, label=label, value=None, unit=unit, formula="",
                  inputs=list(inputs), status="blocked", missing=list(missing),
                  reason=reason)


def compute(answers: Mapping[str, Any], currency: str = "") -> Dict[str, Any]:
    """Every figure the interview can produce, plus what is blocking the rest."""
    values = read_inputs(answers)
    price = values["unit_price"]
    units = values["units_per_month"]
    unit_cost = values["cost_per_unit"]
    fixed = values["fixed_monthly_cost"]
    money = f" {currency}".rstrip() if currency else ""

    figures: List[Figure] = []

    def missing(*keys: str) -> List[str]:
        """The inputs behind a blocked figure that the founder has not answered."""
        return [key for key in keys if values.get(key) is None]

    contrib_inputs = ("unit_price", "cost_per_unit")
    projection_inputs = ("unit_price", "cost_per_unit", "units_per_month",
                         "fixed_monthly_cost")

    # contribution per customer
    contribution: Optional[float] = None
    if missing(*contrib_inputs):
        figures.append(_blocked(
            "contribution_per_unit", "Contribution per customer",
            missing(*contrib_inputs),
            "needs the price one customer pays and the cost to serve them"))
    else:
        contribution = price - unit_cost
        figures.append(Figure(
            key="contribution_per_unit", label="Contribution per customer",
            value=contribution, unit=f"{money}/month".strip(),
            formula=f"{_fmt(price)}{money} - {_fmt(unit_cost)}{money} = "
                    f"{_fmt(contribution)}{money}",
            inputs=list(contrib_inputs),
            reason=("your price does not cover the cost to serve one customer"
                    if contribution <= 0 else "")))

    # contribution margin
    if missing(*contrib_inputs) or not price:
        figures.append(_blocked(
            "contribution_margin", "Contribution margin",
            missing(*contrib_inputs) or (["unit_price"] if not price else []),
            "needs a price and the contribution per customer"))
    else:
        margin = contribution / price * 100.0
        figures.append(Figure(
            key="contribution_margin", label="Contribution margin",
            value=margin, unit="%",
            formula=f"{_fmt(contribution)} / {_fmt(price)} x 100 = {_fmt(margin)}%",
            inputs=list(contrib_inputs)))

    # contribution per month
    monthly_contribution: Optional[float] = None
    if contribution is None or units is None:
        figures.append(_blocked(
            "monthly_contribution", "Contribution per month",
            missing(*contrib_inputs, "units_per_month"),
            "needs the contribution per customer and how many customers pay"))
    else:
        monthly_contribution = contribution * units
        figures.append(Figure(
            key="monthly_contribution", label="Contribution per month",
            value=monthly_contribution, unit=f"{money}/month".strip(),
            formula=f"{_fmt(contribution)}{money} x {_fmt(units, 0)} = "
                    f"{_fmt(monthly_contribution)}{money}",
            inputs=list(contrib_inputs) + ["units_per_month"]))

    # profit per month
    monthly_profit: Optional[float] = None
    if monthly_contribution is None or fixed is None:
        figures.append(_blocked(
            "monthly_profit", "Profit per month",
            missing(*projection_inputs),
            "needs the monthly contribution and the fixed monthly cost"))
    else:
        monthly_profit = monthly_contribution - fixed
        figures.append(Figure(
            key="monthly_profit", label="Profit per month",
            value=monthly_profit, unit=f"{money}/month".strip(),
            formula=f"{_fmt(monthly_contribution)}{money} - {_fmt(fixed)}{money} = "
                    f"{_fmt(monthly_profit)}{money}",
            inputs=list(projection_inputs)))

    # break-even customers
    if missing(*contrib_inputs, "fixed_monthly_cost"):
        figures.append(_blocked(
            "break_even_units", "Customers needed to break even",
            missing(*contrib_inputs, "fixed_monthly_cost"),
            "needs the fixed monthly cost and the contribution per customer"))
    elif contribution <= 0:
        figures.append(_blocked(
            "break_even_units", "Customers needed to break even", [],
            "your price does not cover the cost to serve one customer, so no "
            "number of customers breaks even"))
    else:
        needed = math.ceil(fixed / contribution)
        figures.append(Figure(
            key="break_even_units", label="Customers needed to break even",
            value=float(needed), unit="customers",
            formula=f"ceil({_fmt(fixed)}{money} / {_fmt(contribution)}{money}) = {needed}",
            inputs=["fixed_monthly_cost", "unit_price", "cost_per_unit"],
            reason=(f"you assume {_fmt(units, 0)} paying customers"
                    if units is not None else "")))

    # revenue per year
    if missing("unit_price", "units_per_month"):
        figures.append(_blocked(
            "annual_revenue", "Revenue per year",
            missing("unit_price", "units_per_month"),
            "needs the price one customer pays and how many pay"))
    else:
        annual = price * units * 12.0
        figures.append(Figure(
            key="annual_revenue", label="Revenue per year",
            value=annual, unit=f"{money}/year".strip(),
            formula=f"{_fmt(price)}{money} x {_fmt(units, 0)} x 12 = {_fmt(annual)}{money}",
            inputs=["unit_price", "units_per_month"]))

    # profit per year
    if monthly_profit is None:
        figures.append(_blocked(
            "annual_profit", "Profit per year", missing(*projection_inputs),
            "needs the monthly profit first, which needs every one of the four inputs"))
    else:
        annual_profit = monthly_profit * 12.0
        figures.append(Figure(
            key="annual_profit", label="Profit per year",
            value=annual_profit, unit=f"{money}/year".strip(),
            formula=f"{_fmt(monthly_profit)}{money} x 12 = {_fmt(annual_profit)}{money}",
            inputs=list(projection_inputs)))

    by_key = {figure.key: figure for figure in figures}
    blocked = [figure for figure in figures if figure.status == "blocked"]
    return {
        "figures": [figure.to_dict() for figure in figures],
        "blocked": [figure.to_dict() for figure in blocked],
        "values": dict(values),
        "currency": currency,
        "by_key": by_key,
        "basis": BASIS,
    }


# --------------------------------------------------------------------------- #
# The fund's own thresholds, beside the founder's computed number
# --------------------------------------------------------------------------- #
@dataclass
class CriterionCheck:
    """One rule that sets a number, next to the founder's own number for it."""

    quote_id: str
    quote: str
    kind: str
    threshold: Optional[float]
    threshold_unit: str
    founder_value: Optional[float]
    founder_label: str
    clears: Optional[bool]
    arithmetic: str
    what_must_be_true: str = ""
    status: str = "compared"
    basis: str = BASIS

    def to_dict(self) -> Dict[str, Any]:
        return {"quote_id": self.quote_id, "quote": self.quote,
                "kind": self.kind, "threshold": self.threshold,
                "threshold_unit": self.threshold_unit,
                "founder_value": (None if self.founder_value is None
                                  else round(float(self.founder_value), 4)),
                "founder_label": self.founder_label, "clears": self.clears,
                "arithmetic": self.arithmetic,
                "what_must_be_true": self.what_must_be_true,
                "status": self.status, "basis": self.basis}


def _money_threshold(text: str) -> Optional[Dict[str, Any]]:
    best: Optional[Dict[str, Any]] = None
    for match in MONEY_RE.finditer(text):
        raw = match.group("pre") or match.group("post") or ""
        try:
            amount = float(raw.replace(",", ""))
        except ValueError:
            continue
        period = "year" if _ANNUAL_RE.search(text) else (
            "month" if _MONTHLY_RE.search(text) else "unstated")
        if best is None or amount > best["amount"]:
            best = {"amount": amount, "period": period}
    return best


def criteria_checks(programme: Any, answers: Mapping[str, Any],
                    snapshot: Any = None, currency: str = "") -> List[CriterionCheck]:
    """Every fund rule that sets a revenue, customer or timeline bar, with the comparison."""
    computed = compute(answers, currency=currency)
    figures = computed["by_key"]
    values = computed["values"]
    money = f" {currency}".rstrip() if currency else ""
    checks: List[CriterionCheck] = []

    for chunk in _chunks(programme, snapshot):
        text = str(chunk.get("text", "") or "")
        if not text:
            continue
        quote_id = str(chunk.get("id", ""))

        if _TIMELINE_RE.search(text) and _CUSTOMER_RE.search(text):
            match = _TIMELINE_RE.search(text)
            months = None
            if match.group(1):
                months = int(match.group(1)) * (12 if match.group(2).lower() == "year"
                                                else 1)
            elif match.group(3):
                months = int(match.group(3))
            units = values.get("units_per_month")
            if units is None:
                checks.append(CriterionCheck(
                    quote_id=quote_id, quote=text, kind="timeline",
                    threshold=float(months) if months else None,
                    threshold_unit="months to the first paying customer",
                    founder_value=None,
                    founder_label="months to your first paying customer",
                    clears=None,
                    arithmetic=("blocked: your numbers do not say how many customers "
                                "pay, so there is no month to compare"),
                    what_must_be_true=("at least one paying customer in your numbers, "
                                       "which sets the first paying customer at month 0"),
                    status="blocked"))
            else:
                first_month = 0 if units >= 1 else None
                clears = None if first_month is None else (
                    months is None or first_month <= months)
                checks.append(CriterionCheck(
                    quote_id=quote_id, quote=text, kind="timeline",
                    threshold=float(months) if months else None,
                    threshold_unit="months to the first paying customer",
                    founder_value=(None if first_month is None else float(first_month)),
                    founder_label="months to your first paying customer",
                    clears=clears,
                    arithmetic=(
                        f"your numbers assume {_fmt(units, 0)} paying customers, so the "
                        f"first one pays in month {first_month}, against "
                        f"{months} months in the rule"
                        if first_month is not None else
                        "your numbers assume no paying customers, so the first one has "
                        "no month"),
                    what_must_be_true=("at least one paying customer per month in your "
                                       "assumptions"),
                    status=("blocked" if first_month is None else "compared")))
            continue

        if _REVENUE_RE.search(text):
            threshold = _money_threshold(text)
            revenue = figures["annual_revenue"]
            if threshold is None:
                checks.append(CriterionCheck(
                    quote_id=quote_id, quote=text, kind="revenue", threshold=None,
                    threshold_unit="", founder_value=revenue.value,
                    founder_label="your revenue per year", clears=None,
                    arithmetic=(f"the rule states no amount; your numbers give "
                                f"{_fmt(revenue.value)}{money} per year"
                                if revenue.value is not None else
                                "the rule states no amount, and your revenue is not "
                                "computed yet"),
                    what_must_be_true="nothing numeric: the rule asks for revenue "
                                      "without setting a figure",
                    status="no number in the rule"))
                continue
            needed_annual = threshold["amount"]
            if threshold["period"] == "month":
                needed_annual = threshold["amount"] * 12.0
            if revenue.value is None:
                checks.append(CriterionCheck(
                    quote_id=quote_id, quote=text, kind="revenue",
                    threshold=needed_annual,
                    threshold_unit=f"{money}/year".strip(),
                    founder_value=None, founder_label="your revenue per year",
                    clears=None,
                    arithmetic=("blocked: revenue needs the price one customer pays "
                                "and how many pay"),
                    what_must_be_true=f"at least {_fmt(needed_annual)}{money} a year",
                    status="blocked"))
                continue
            clears = revenue.value >= needed_annual
            gap = revenue.value - needed_annual
            price = values.get("unit_price")
            what = ""
            if price:
                needed_units = math.ceil(needed_annual / 12.0 / price)
                what = (f"you need at least {needed_units} paying customer(s) a month at "
                        f"{_fmt(price)}{money} to reach {_fmt(needed_annual)}{money} a "
                        f"year")
            checks.append(CriterionCheck(
                quote_id=quote_id, quote=text, kind="revenue",
                threshold=needed_annual, threshold_unit=f"{money}/year".strip(),
                founder_value=revenue.value, founder_label="your revenue per year",
                clears=clears,
                arithmetic=(f"{_fmt(revenue.value)}{money}/year against "
                            f"{_fmt(needed_annual)}{money}/year needed: "
                            + (f"clears by {_fmt(gap)}{money}" if clears
                               else f"short by {_fmt(abs(gap))}{money}")),
                what_must_be_true=what))
            continue

        if _CUSTOMER_RE.search(text) and _CUSTOMER_COUNT_RE.search(text):
            match = _CUSTOMER_COUNT_RE.search(text)
            needed = float(match.group(1))
            units = figures["break_even_units"]
            founder_units = values.get("units_per_month")
            if founder_units is None:
                checks.append(CriterionCheck(
                    quote_id=quote_id, quote=text, kind="customers",
                    threshold=needed, threshold_unit="paying customers",
                    founder_value=None,
                    founder_label="your paying customers per month", clears=None,
                    arithmetic="blocked: your numbers do not say how many customers pay",
                    what_must_be_true=f"at least {_fmt(needed, 0)} paying customers a month",
                    status="blocked"))
                continue
            clears = founder_units >= needed
            gap = founder_units - needed
            checks.append(CriterionCheck(
                quote_id=quote_id, quote=text, kind="customers",
                threshold=needed, threshold_unit="paying customers",
                founder_value=founder_units,
                founder_label="your paying customers per month", clears=clears,
                arithmetic=(f"{_fmt(founder_units, 0)} paying customers against "
                            f"{_fmt(needed, 0)} needed: "
                            + (f"clears by {_fmt(gap, 0)}" if clears
                               else f"short by {_fmt(abs(gap), 0)}")),
                what_must_be_true=f"at least {_fmt(needed, 0)} paying customers a month"
                                  + (f" (your break-even is {_fmt(units.value, 0)})"
                                     if units.value is not None else "")))
            continue

        if _SUSTAIN_RE.search(text):
            profit = figures["monthly_profit"]
            checks.append(CriterionCheck(
                quote_id=quote_id, quote=text, kind="sustain", threshold=None,
                threshold_unit="", founder_value=profit.value,
                founder_label="your profit per month", clears=None,
                arithmetic=(f"the rule asks how this continues and sets no figure; your "
                            f"numbers give {_fmt(profit.value)}{money} profit a month"
                            if profit.value is not None else
                            "the rule asks how this continues; your profit is not "
                            "computed yet"),
                what_must_be_true=("nothing numeric: the rule asks for a plan, so answer "
                                   "it in words"),
                status="no number in the rule"))

    seen = set()
    unique: List[CriterionCheck] = []
    for check in checks:
        if check.quote_id in seen:
            continue
        seen.add(check.quote_id)
        unique.append(check)
    return unique
