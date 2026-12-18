"""Deadline parsing and DST-accurate timezone conversion via zoneinfo.

Never guesses a missing year or a missing timezone: it reports the ambiguity.
"""
from __future__ import annotations

import re
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from typing import Any, Optional, Tuple
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

STALE_AFTER_DAYS = 7
STALE_WARNING = ("STALE DATA WARNING: rule snapshot is >7 days old "
                 "— verify official deadline before acting.")

OK = "OK"
AMBIGUOUS_TIMEZONE = "AMBIGUOUS_TIMEZONE"
AMBIGUOUS_YEAR = "AMBIGUOUS_YEAR"

TZ_ABBREVIATIONS = {
    "UTC": "UTC", "GMT": "UTC",
    "CET": "Europe/Paris", "CEST": "Europe/Paris",
    "EET": "Africa/Cairo", "EEST": "Africa/Cairo",
    "PST": "America/Los_Angeles", "PDT": "America/Los_Angeles",
    "EST": "America/New_York", "EDT": "America/New_York",
}

_MONTHS = {m.lower(): i for i, m in enumerate(
    ["January", "February", "March", "April", "May", "June", "July",
     "August", "September", "October", "November", "December"], start=1)}


@dataclass
class DeadlineResult:
    status: str
    raw: str
    deadline_utc: Optional[datetime] = None
    timezone_name: Optional[str] = None
    note: str = ""

    @property
    def ok(self) -> bool:
        return self.status == OK


def _resolve_tz(token: str) -> Optional[str]:
    if not token:
        return None
    if token.upper() in TZ_ABBREVIATIONS:
        return TZ_ABBREVIATIONS[token.upper()]
    try:
        ZoneInfo(token)
        return token
    except (ZoneInfoNotFoundError, ValueError, KeyError):
        return None


def parse_deadline(raw: str, tz_guess: Optional[str] = None) -> DeadlineResult:
    """Parse a deadline string. Returns OK, AMBIGUOUS_TIMEZONE or AMBIGUOUS_YEAR."""
    text = " ".join(str(raw or "").split())
    if not text:
        return DeadlineResult(AMBIGUOUS_YEAR, str(raw or ""), note="EMPTY_INPUT")

    tz_token = None
    tz_match = re.search(r"\b([A-Za-z]+/[A-Za-z_]+|[A-Z]{2,5})\s*$", text)
    if tz_match:
        tz_token = tz_match.group(1)
        candidate = _resolve_tz(tz_token)
        if candidate:
            text = text[:tz_match.start()].strip()
        else:
            tz_token = None

    tz_name = _resolve_tz(tz_token) if tz_token else None
    if tz_name is None and tz_guess:
        tz_name = _resolve_tz(tz_guess)

    date_part: Optional[Tuple[int, int, int]] = None
    hour, minute = 0, 0
    has_time = False

    m = re.search(r"\b(\d{4})-(\d{1,2})-(\d{1,2})\b", text)
    if m:
        date_part = (int(m.group(1)), int(m.group(2)), int(m.group(3)))
    else:
        m = re.search(r"\b(\d{1,2})\s+([A-Za-z]+)\s+(\d{4})\b", text)
        if m and m.group(2).lower() in _MONTHS:
            date_part = (int(m.group(3)), _MONTHS[m.group(2).lower()], int(m.group(1)))
        elif (m := re.search(r"\b([A-Za-z]+)\s+(\d{1,2}),?\s+(\d{4})\b", text)) \
                and m.group(1).lower() in _MONTHS:
            # month-first: "December 18, 2026" / "Dec 18 2026"
            date_part = (int(m.group(3)), _MONTHS[m.group(1).lower()], int(m.group(2)))
        else:
            m = re.search(r"\b(\d{1,2})/(\d{1,2})/(\d{4})\b", text)
            if m:
                date_part = (int(m.group(3)), int(m.group(2)), int(m.group(1)))
            else:
                m = re.search(r"\b(\d{1,2})\s+([A-Za-z]+)\b(?!\s*\d{4})", text)
                if m and m.group(2).lower() in _MONTHS:
                    return DeadlineResult(
                        AMBIGUOUS_YEAR, str(raw), timezone_name=tz_name,
                        note=f"Year missing for {m.group(1)} {m.group(2)}")

    t = re.search(r"\b(\d{1,2}):(\d{2})\b", text)
    if t:
        hour, minute = int(t.group(1)), int(t.group(2))
        has_time = True

    if date_part is None:
        # A distinct note: nothing about a year is ambiguous here, there is simply no
        # date this parser can read, and a human has to supply one.
        return DeadlineResult(AMBIGUOUS_YEAR, str(raw), timezone_name=tz_name,
                              note="NO_PARSEABLE_DATE: no date pattern matched the text")
    if tz_name is None:
        return DeadlineResult(AMBIGUOUS_TIMEZONE, str(raw), timezone_name=None,
                              note="No timezone in text and none supplied")
    try:
        local = datetime(date_part[0], date_part[1], date_part[2], hour, minute,
                         tzinfo=ZoneInfo(tz_name))
    except ValueError as exc:
        return DeadlineResult(AMBIGUOUS_YEAR, str(raw), timezone_name=tz_name,
                              note=f"Invalid date: {exc}")
    return DeadlineResult(OK, str(raw), deadline_utc=local.astimezone(timezone.utc),
                          timezone_name=tz_name,
                          note="" if has_time else "No time stated; assumed 00:00 local")


def to_local(deadline_utc: datetime, tz: Any) -> datetime:
    """Convert a UTC instant to a named zone, DST-accurate.

    `tz` may be an IANA string ("Europe/Paris") or an already-built ZoneInfo.
    """
    if deadline_utc.tzinfo is None:
        deadline_utc = deadline_utc.replace(tzinfo=timezone.utc)
    zone = tz if isinstance(tz, ZoneInfo) else ZoneInfo(str(tz))
    return deadline_utc.astimezone(zone)


def hours_remaining(deadline_utc: Optional[datetime],
                    now_utc: Optional[datetime] = None) -> float:
    """Hours until the deadline, floored at 0.0. Missing deadline -> 0.0."""
    if deadline_utc is None:
        return 0.0
    if deadline_utc.tzinfo is None:
        deadline_utc = deadline_utc.replace(tzinfo=timezone.utc)
    now_utc = now_utc or datetime.now(timezone.utc)
    if now_utc.tzinfo is None:
        now_utc = now_utc.replace(tzinfo=timezone.utc)
    return max(0.0, (deadline_utc - now_utc).total_seconds() / 3600.0)


def staleness(snapshot: Any, now_utc: Optional[datetime] = None) -> Optional[str]:
    """Exact warning string when the snapshot is older than 7 days, else None."""
    fetched = getattr(snapshot, "fetched_at_utc", None)
    if fetched is None:
        return STALE_WARNING
    if fetched.tzinfo is None:
        fetched = fetched.replace(tzinfo=timezone.utc)
    now_utc = now_utc or datetime.now(timezone.utc)
    if now_utc.tzinfo is None:
        now_utc = now_utc.replace(tzinfo=timezone.utc)
    if now_utc - fetched > timedelta(days=STALE_AFTER_DAYS):
        return STALE_WARNING
    return None
