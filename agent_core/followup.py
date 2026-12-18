"""Follow-up tracker: what was submitted, when, to whom, what is next, and feedback.

A local record kept on the run state and saved in `state.json` with everything
else. No email is sent, no account is touched, nothing is scheduled: this module
only stores and orders what the founder tells it.

Every date is an ISO calendar date (`YYYY-MM-DD`) and is validated on the way in,
so an entry that says "next action due" always carries a date that can be sorted
and compared against today.
"""
from __future__ import annotations

import re
from dataclasses import replace
from datetime import date, datetime, timezone
from typing import Any, Dict, List, Optional, Sequence

from .models import FollowUp

DATE_FORMAT = "%Y-%m-%d"
_DATE_RE = re.compile(r"^\d{4}-\d{2}-\d{2}$")

EDITABLE_FIELDS = ("programme_id", "programme_name", "submitted_at", "submitted_to",
                   "next_action", "next_action_due", "feedback")


def parse_date(value: Any, field_name: str = "date") -> Optional[date]:
    """An ISO date, or None for an empty value. Anything else raises ValueError."""
    text = str(value or "").strip()
    if not text:
        return None
    if not _DATE_RE.match(text):
        raise ValueError(f"{field_name} must be an ISO date (YYYY-MM-DD), got {value!r}")
    try:
        return datetime.strptime(text, DATE_FORMAT).date()
    except ValueError as exc:
        raise ValueError(f"{field_name} is not a real date: {value!r} ({exc})") from exc


def _validate(submitted_at: str, next_action: str, next_action_due: str) -> None:
    parse_date(submitted_at, "submitted_at")
    parse_date(next_action_due, "next_action_due")
    if str(next_action or "").strip() and not str(next_action_due or "").strip():
        raise ValueError(
            "a next action needs a due date: a next step with no date is not a plan")


def new_entry(programme_id: str, programme_name: str = "", submitted_at: str = "",
              submitted_to: str = "", next_action: str = "", next_action_due: str = "",
              feedback: str = "", entry_id: str = "") -> FollowUp:
    """Build one tracker entry. Raises ValueError on a bad or missing date."""
    _validate(submitted_at, next_action, next_action_due)
    pid = str(programme_id or "").strip()
    if not pid:
        raise ValueError("a follow-up entry needs the programme it belongs to")
    now = datetime.now(timezone.utc)
    identifier = str(entry_id or "").strip() or (
        f"fu-{pid}-{now.strftime('%Y%m%dT%H%M%S%f')}")
    return FollowUp(
        entry_id=identifier,
        programme_id=pid,
        programme_name=str(programme_name or ""),
        submitted_at=str(submitted_at or "").strip(),
        submitted_to=str(submitted_to or "").strip(),
        next_action=str(next_action or "").strip(),
        next_action_due=str(next_action_due or "").strip(),
        feedback=str(feedback or "").strip(),
        created_at_utc=now,
        updated_at_utc=now,
    )


def entries(state: Any) -> List[FollowUp]:
    return list(getattr(state, "followups", []) or [])


def add(state: Any, entry: FollowUp) -> FollowUp:
    """Append an entry to the run state (which is what state.json serialises)."""
    if not hasattr(state, "followups"):
        raise ValueError("this run state cannot hold follow-ups")
    existing = {item.entry_id for item in entries(state)}
    if entry.entry_id in existing:
        raise ValueError(f"a follow-up entry with id {entry.entry_id!r} already exists")
    state.followups.append(entry)
    return entry


def find(state: Any, entry_id: str) -> FollowUp:
    for entry in entries(state):
        if entry.entry_id == str(entry_id):
            return entry
    raise KeyError(f"no follow-up entry {entry_id!r}")


def update(state: Any, entry_id: str, **fields: Any) -> FollowUp:
    """Change the editable fields of one entry. Unknown fields raise ValueError."""
    entry = find(state, entry_id)
    unknown = [key for key in fields if key not in EDITABLE_FIELDS]
    if unknown:
        raise ValueError(f"cannot update {unknown}: editable fields are "
                         f"{list(EDITABLE_FIELDS)}")
    merged = {key: getattr(entry, key) for key in EDITABLE_FIELDS}
    merged.update({key: str(value or "").strip() for key, value in fields.items()})
    _validate(merged["submitted_at"], merged["next_action"], merged["next_action_due"])
    updated = replace(entry, updated_at_utc=datetime.now(timezone.utc), **merged)
    for index, item in enumerate(state.followups):
        if item.entry_id == entry.entry_id:
            state.followups[index] = updated
            break
    return updated


def remove(state: Any, entry_id: str) -> bool:
    for index, item in enumerate(entries(state)):
        if item.entry_id == str(entry_id):
            del state.followups[index]
            return True
    return False


def next_actions(state: Any, today: Optional[date] = None) -> List[Dict[str, Any]]:
    """Open next actions, soonest first. Overdue ones are flagged, not hidden."""
    current = today or datetime.now(timezone.utc).date()
    rows: List[Dict[str, Any]] = []
    for entry in entries(state):
        if not entry.next_action:
            continue
        due = parse_date(entry.next_action_due, "next_action_due")
        days_left = (due - current).days if due is not None else None
        rows.append({
            "entry_id": entry.entry_id,
            "programme_id": entry.programme_id,
            "programme_name": entry.programme_name,
            "next_action": entry.next_action,
            "next_action_due": entry.next_action_due,
            "days_left": days_left,
            "overdue": bool(days_left is not None and days_left < 0),
        })
    rows.sort(key=lambda row: (row["days_left"] is None, row["days_left"] or 0,
                               row["programme_id"]))
    return rows


def to_rows(state: Any) -> List[Dict[str, Any]]:
    """The tracker as table rows, in the order the founder entered them."""
    return [{
        "entry_id": entry.entry_id,
        "programme": entry.programme_name or entry.programme_id,
        "submitted": entry.submitted_at or "-",
        "to": entry.submitted_to or "-",
        "next_action": entry.next_action or "-",
        "due": entry.next_action_due or "-",
        "feedback": entry.feedback or "-",
    } for entry in entries(state)]


def render_markdown(state: Any, today: Optional[date] = None) -> str:
    """The tracker as a page, with the overdue actions called out."""
    rows = to_rows(state)
    lines = ["# Follow-up tracker", ""]
    if not rows:
        lines += ["_Nothing recorded yet._", ""]
        return "\n".join(lines)
    lines += ["| Programme | Submitted | To | Next action | Due | Feedback |",
              "| --- | --- | --- | --- | --- | --- |"]
    for row in rows:
        lines.append(f"| {row['programme']} | {row['submitted']} | {row['to']} | "
                     f"{row['next_action']} | {row['due']} | {row['feedback']} |")
    lines.append("")
    overdue = [row for row in next_actions(state, today) if row["overdue"]]
    if overdue:
        lines += ["## Overdue", ""]
        for row in overdue:
            lines.append(f"- {row['programme_name'] or row['programme_id']}: "
                         f"{row['next_action']} (due {row['next_action_due']}, "
                         f"{abs(row['days_left'])} day(s) late)")
        lines.append("")
    lines += ["> Recorded by hand. This tool sends no email and touches no account.", ""]
    return "\n".join(lines)
