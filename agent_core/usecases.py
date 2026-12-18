"""Use cases and a best case that is arithmetic, not encouragement.

Use cases: for a chosen programme, a short set of named cases built from the
rulebook's own language about what it backs, plus the founder's own answers about
who pays and what for. Each one is a sentence the founder could paste into an
application, tied to the quoted rule, and marked as a suggestion to edit. A case
whose inputs are missing is blocked and names what it needs; it is never filled in.

Best case: what the award buys (from the budget plan, every line quoted), what has
to be delivered and by when (from the rulebook's own asks and the parsed deadline),
the milestone dates the rulebook itself sets, and what the founder's own numbers
reach by that date. If the rulebook says nothing about a next round, this says so
instead of inventing one.

No market sizes, no partners, no customers, no revenue figure appears here that the
founder did not type or the rulebook did not state.
"""
from __future__ import annotations

import re
from dataclasses import dataclass, field
from datetime import datetime, timedelta, timezone
from typing import Any, Dict, List, Mapping, Optional, Sequence

from . import budget as budget_module
from . import economics
from .brief import ASKS_LATER, WANTS_TO_KNOW, build_brief
from .budget import _chunks

#: "The fund supports deep-technology ventures with a hardware or scientific core."
#: Deliberately not "targets": "the prize targets pre-incorporation student teams"
#: describes who is eligible, not what the fund backs.
THEME_RE = re.compile(
    r"(?:funds|supports|backs|finances|invests in|is for|awards?\s+"
    r"(?:prizes?|grants?)\s+to)\s+(?P<phrase>.+?)(?:\.\s|\.$|$)", re.I)
#: "Applicants must describe the problem, the target user and the measurable outcome."
ASK_RE = re.compile(
    r"(?:must|should|are encouraged to|is encouraged to|is asked to|are asked to)\s+"
    r"(?P<verb>describe|explain|demonstrate|show|set out|outline|provide)\s+"
    r"(?P<phrase>.+?)(?:\.\s|\.$|$)", re.I)
#: Anything the rulebook says about what happens after the programme.
FOLLOWON_RE = re.compile(
    r"next (?:round|stage|phase)|follow-on|scale-?up|phase (?:two|2)|invited to|"
    r"shortlisted|alumni", re.I)
#: A document that is only due after the programme, so it cannot be dated at submission.
AFTER_RE = re.compile(
    r"after the programme|final report|upon completion|at the end of|within\s+\d+\s+"
    r"(?:month|week|year)s?\s+(?:of|after)", re.I)
#: A document that has to exist at or before submission.
SUBMISSION_RE = re.compile(
    r"before submission|at submission|with the application|must accompany|"
    r"before the deadline|at the time of submission", re.I)

MAX_USE_CASES = 4
MAX_DELIVERABLES = 6
MAX_THEME_CHARS = 160


@dataclass
class UseCase:
    """One suggested use case: the founder's words plus the fund's own sentence."""

    sentence: str
    theme: str
    rule_quote_id: str
    rule_quote: str
    uses: List[str] = field(default_factory=list)
    missing: List[str] = field(default_factory=list)
    status: str = "suggestion to edit"
    note: str = ""
    basis: str = "your answers plus the rulebook's own words"

    def to_dict(self) -> Dict[str, Any]:
        return {"sentence": self.sentence, "theme": self.theme,
                "rule_quote_id": self.rule_quote_id, "rule_quote": self.rule_quote,
                "uses": list(self.uses), "missing": list(self.missing),
                "status": self.status, "note": self.note, "basis": self.basis}


def _clip(phrase: str) -> str:
    phrase = " ".join(str(phrase or "").split()).strip(" .,;:")
    if len(phrase) > MAX_THEME_CHARS:
        phrase = phrase[:MAX_THEME_CHARS].rsplit(" ", 1)[0]
    return phrase


def _anchor(text: str) -> Dict[str, str]:
    """What a rulebook sentence gives a use case: what the fund backs, or what it asks for.

    `backs` is the fund saying what it funds ("The fund supports ..."). `asks` is the
    fund saying what an application must describe or show, which is the next best
    anchor when the rulebook never states what it funds.
    """
    match = THEME_RE.search(text)
    if match:
        phrase = _clip(match.group("phrase"))
        if phrase:
            return {"kind": "backs", "phrase": phrase}
    match = ASK_RE.search(text)
    if match:
        phrase = _clip(match.group("phrase"))
        if phrase:
            return {"kind": "asks", "phrase": phrase, "verb": match.group("verb").lower()}
    return {}


def build_use_cases(programme: Any, answers: Optional[Mapping[str, str]] = None,
                    snapshot: Any = None, currency: str = "",
                    limit: int = MAX_USE_CASES) -> List[UseCase]:
    """A short set of named use cases, each tied to a quoted rule."""
    given = {str(key): str(value).strip() for key, value in (answers or {}).items()}
    payer = given.get("who_pays", "")
    offering = given.get("what_they_pay_for", "")
    price = None
    try:
        price = economics.parse_number(given.get("unit_price"), "unit_price")
    except ValueError:
        price = None
    money = f" {currency}".rstrip() if currency else ""

    missing_answers: List[str] = []
    if not payer:
        missing_answers.append("who_pays")
    if not offering:
        missing_answers.append("what_they_pay_for")

    price_text = ""
    if price is not None and price > 0:
        price_text = f" {price:,.2f}{money} a month"

    cases: List[UseCase] = []
    seen: set = set()
    for chunk in _chunks(programme, snapshot):
        text = str(chunk.get("text", "") or "")
        quote_id = str(chunk.get("id", ""))
        anchor = _anchor(text)
        if not anchor or quote_id in seen:
            continue
        seen.add(quote_id)
        theme = anchor["phrase"]
        if missing_answers:
            cases.append(UseCase(
                sentence="", theme=theme, rule_quote_id=quote_id, rule_quote=text,
                uses=[], missing=list(missing_answers), status="blocked",
                note=("this use case needs your answer to "
                      + " and ".join(m.replace("_", " ") for m in missing_answers)
                      + " before it can be written")))
            if len(cases) >= limit:
                break
            continue
        if anchor["kind"] == "backs":
            sentence = (f"Our customers are {payer}, who pay{price_text} for "
                        f"{offering}, which is how this project contributes to what "
                        f"[{quote_id}] describes as \"{theme}\".")
        else:
            sentence = (f"Our customers are {payer}, who pay{price_text} for "
                        f"{offering}. [{quote_id}] asks applicants to "
                        f"{anchor.get('verb', 'describe')} {theme}.")
        note = "a suggestion to edit, not a claim: check it against what you can prove"
        if price is None:
            note += "; the price is left out because your numbers do not state one yet"
        cases.append(UseCase(
            sentence=sentence, theme=theme, rule_quote_id=quote_id, rule_quote=text,
            uses=["who_pays", "what_they_pay_for"] + (["unit_price"]
                                                      if price is not None else []),
            missing=[] if price is not None else ["unit_price"],
            status="suggestion to edit", note=note))
        if len(cases) >= limit:
            break
    return cases


@dataclass
class BestCase:
    """The arithmetic version of "best case": award in, milestones and numbers out."""

    award_amount: float = 0.0
    currency: str = ""
    buys: List[Dict[str, Any]] = field(default_factory=list)
    deliverables: List[Dict[str, Any]] = field(default_factory=list)
    milestones: List[Dict[str, Any]] = field(default_factory=list)
    projection: List[Dict[str, Any]] = field(default_factory=list)
    next_round: Dict[str, Any] = field(default_factory=dict)
    blocked: List[Dict[str, Any]] = field(default_factory=list)
    notes: List[str] = field(default_factory=list)
    #: Never a prediction: every number below is the founder's own assumption.
    is_prediction: bool = False

    def to_dict(self) -> Dict[str, Any]:
        return {"award_amount": round(float(self.award_amount), 2),
                "currency": self.currency, "buys": [dict(x) for x in self.buys],
                "deliverables": [dict(x) for x in self.deliverables],
                "milestones": [dict(x) for x in self.milestones],
                "projection": [dict(x) for x in self.projection],
                "next_round": dict(self.next_round),
                "blocked": [dict(x) for x in self.blocked],
                "notes": list(self.notes), "is_prediction": False}


def _deadline_date(programme: Any) -> Optional[datetime]:
    deadline = getattr(programme, "deadline_utc", None)
    if not isinstance(deadline, datetime):
        return None
    return deadline if deadline.tzinfo else deadline.replace(tzinfo=timezone.utc)


def build_best_case(programme: Any, answers: Optional[Mapping[str, str]] = None,
                    award_amount: Optional[float] = None, snapshot: Any = None,
                    currency: str = "") -> BestCase:
    """What the award buys, what is due when, and what your numbers reach by then."""
    given = {str(key): str(value).strip() for key, value in (answers or {}).items()}
    plan = budget_module.plan_from_rulebook(programme, award_amount=award_amount,
                                            snapshot=snapshot)
    case = BestCase(award_amount=plan.award_amount,
                    currency=plan.currency or currency)

    # 1. what the award buys
    for line in plan.lines:
        if line.amount <= 0:
            continue
        case.buys.append({"category": line.category, "amount": round(line.amount, 2),
                          "rule_quote_id": (line.rule_quote_ids[0]
                                            if line.rule_quote_ids else ""),
                          "status": line.status})
    if not case.buys:
        case.blocked.append({
            "key": "award_amount", "missing": ["award_amount"],
            "reason": ("no award amount is set, so the best case has nothing to buy: "
                       "enter the amount you are planning against")})

    # 2. what has to be delivered, and by when
    deadline = _deadline_date(programme)
    deadline_text = ""
    if deadline is not None:
        deadline_text = deadline.astimezone(timezone.utc).strftime("%Y-%m-%d")
    brief = build_brief(programme, snapshot)
    for line in brief.asks_later[:MAX_DELIVERABLES]:
        after = bool(AFTER_RE.search(line.text))
        if after:
            due, note = "", "this one falls after the programme, so it has no date yet"
        elif deadline_text:
            due = deadline_text
            note = ("" if SUBMISSION_RE.search(line.text)
                    else "the rulebook does not date this one; it is listed at the deadline")
        else:
            due, note = "", "the rulebook states no deadline"
        case.deliverables.append({
            "text": line.text, "quote_id": line.quote_id, "stage": "at submission",
            "due": due, "note": note})
    for line in brief.wants_to_know[:MAX_DELIVERABLES]:
        case.deliverables.append({
            "text": line.text, "quote_id": line.quote_id, "stage": "in the application",
            "due": deadline_text,
            "note": "" if deadline_text else "the rulebook states no deadline"})
    if not case.deliverables:
        case.blocked.append({
            "key": "deliverables", "missing": [],
            "reason": "the rulebook states nothing the founder has to deliver"})

    # 3. the milestones the rulebook itself sets, and the numbers at that date
    values = economics.read_inputs(given)
    checks = economics.criteria_checks(programme, given, snapshot=snapshot,
                                       currency=case.currency)
    computed = economics.compute(given, currency=case.currency)
    figures = computed["by_key"]
    price = values.get("unit_price")
    units = values.get("units_per_month")
    contribution = figures["contribution_per_unit"].value
    fixed = values.get("fixed_monthly_cost")

    for check in checks:
        if check.kind != "timeline" or not check.threshold:
            continue
        months = int(check.threshold)
        date_text = ""
        if deadline is not None:
            date_text = (deadline + timedelta(days=int(months * 30.44))).strftime("%Y-%m-%d")
        case.milestones.append({
            "label": "first paying customer",
            "months": months, "date": date_text, "quote_id": check.quote_id,
            "quote": check.quote,
            "clears": check.clears,
            "arithmetic": check.arithmetic})
        if price is not None and units is not None:
            revenue = price * units * months
            case.projection.append({
                "label": f"revenue by month {months}",
                "value": round(revenue, 2),
                "unit": f"{case.currency}/total".strip("/"),
                "formula": (f"{price:,.2f} x {units:,.0f} x {months} = "
                            f"{revenue:,.2f}"),
                "basis": economics.BASIS})
            if contribution is not None:
                total_contribution = contribution * units * months
                case.projection.append({
                    "label": f"contribution by month {months}",
                    "value": round(total_contribution, 2),
                    "unit": f"{case.currency}/total".strip("/"),
                    "formula": (f"{contribution:,.2f} x {units:,.0f} x {months} = "
                                f"{total_contribution:,.2f}"),
                    "basis": economics.BASIS})
                if fixed is not None:
                    profit = total_contribution - fixed * months
                    case.projection.append({
                        "label": f"profit by month {months}",
                        "value": round(profit, 2),
                        "unit": f"{case.currency}/total".strip("/"),
                        "formula": (f"{total_contribution:,.2f} - "
                                    f"{fixed:,.2f} x {months} = {profit:,.2f}"),
                        "basis": economics.BASIS})
        else:
            case.blocked.append({
                "key": f"projection_month_{months}",
                "missing": [k for k in ("unit_price", "units_per_month")
                            if values.get(k) is None],
                "reason": ("the projection to that date needs the price one customer "
                           "pays and how many pay")})
    if case.projection:
        case.notes.append(
            "The projection assumes the same number of paying customers every month. "
            "That is your assumption, not a forecast.")

    # 4. what comes after, only if the rulebook says it
    followon = next((chunk for chunk in _chunks(programme, snapshot)
                     if FOLLOWON_RE.search(str(chunk.get("text", "") or ""))), None)
    if followon is not None:
        case.next_round = {
            "stated": True, "quote_id": str(followon.get("id", "")),
            "quote": str(followon.get("text", "")),
            "note": "this is what the rulebook states, quoted; it is not a promise"}
    else:
        case.next_round = {
            "stated": False, "quote_id": "", "quote": "",
            "note": ("the rulebook does not state what happens after the programme, so "
                     "there is no next round to describe here. Nothing on this page "
                     "predicts a funder's decision.")}
    if not case.milestones:
        case.notes.append(
            "The rulebook sets no dated milestone, so the projection has no date to run to.")
    case.notes.append(
        "Every number here comes from what you typed or from the rulebook's own "
        "sentence. None of it is a market estimate.")
    return case


def render_markdown(use_cases: Sequence[UseCase], case: BestCase,
                    programme_name: str = "") -> str:
    """Both sections as a page a founder can edit or a funder can read."""
    lines = [f"# Use cases and best case{' - ' + programme_name if programme_name else ''}",
             ""]
    lines += ["## Use cases (suggestions to edit)", ""]
    if not use_cases:
        lines.append("_The rulebook names nothing this tool could turn into a use case._")
    for index, item in enumerate(use_cases, start=1):
        lines += [f"### {index}. [{item.rule_quote_id}]", ""]
        if item.status == "blocked":
            lines.append(f"- blocked: {item.note}")
        else:
            lines.append(f"> {item.sentence}")
        lines += [f"- rule: [{item.rule_quote_id}] \"{item.rule_quote}\"",
                  f"- status: {item.status}", ""]
    lines += ["## Best case", ""]
    lines += [f"- Award: {case.award_amount:,.2f} {case.currency}".rstrip(), ""]
    if case.buys:
        lines += ["| What the award buys | Amount | Rule |", "| --- | --- | --- |"]
        for row in case.buys:
            lines.append(f"| {row['category']} | {row['amount']:,.2f} | "
                         f"{row['rule_quote_id'] or '-'} |")
        lines.append("")
    if case.deliverables:
        lines += ["| Deliverable | Stage | Due | Rule |", "| --- | --- | --- | --- |"]
        for row in case.deliverables:
            lines.append(f"| {row['text'][:80]} | {row['stage']} | "
                         f"{row['due'] or '-'} | {row['quote_id']} |")
        lines.append("")
    if case.milestones:
        for row in case.milestones:
            lines.append(f"- Milestone: {row['label']} within {row['months']} months"
                         + (f", by {row['date']}" if row["date"] else "")
                         + f" ([{row['quote_id']}]) - {row['arithmetic']}")
        lines.append("")
    if case.projection:
        lines += ["| Projection | Value | Formula |", "| --- | --- | --- |"]
        for row in case.projection:
            lines.append(f"| {row['label']} | {row['value']:,.2f} | {row['formula']} |")
        lines.append("")
    if case.blocked:
        lines += ["## Blocked", ""]
        for row in case.blocked:
            lines.append(f"- {row['reason']}"
                         + (f" (missing: {', '.join(row['missing'])})"
                            if row["missing"] else ""))
        lines.append("")
    lines += ["## After the programme", "",
              (f"- [{case.next_round.get('quote_id')}] "
               f"\"{case.next_round.get('quote')}\"" if case.next_round.get("stated")
               else "- not stated in the rulebook"),
              f"- {case.next_round.get('note', '')}", ""]
    for note in case.notes:
        lines.append(f"> {note}")
    lines.append("")
    return "\n".join(lines)
