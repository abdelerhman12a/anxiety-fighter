"""Append-only audit log, markdown report renderer and locked export."""
from __future__ import annotations

import copy
import json
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, Optional

from .checkpoint import assert_unlocked
from .deadlines import STALE_WARNING, staleness, to_local
from .models import AuditRecord
from .verify import THRESHOLD


def append_record(state: Any, event: str, payload: Optional[Dict[str, Any]] = None,
                  ts: Optional[datetime] = None) -> AuditRecord:
    """Append an immutable audit record. Payload must be JSON-serializable."""
    stored = copy.deepcopy(payload or {})
    try:
        json.dumps(stored)
    except (TypeError, ValueError) as exc:
        raise ValueError(f"Audit payload is not JSON-serializable: {exc}") from exc
    record = AuditRecord(ts_utc=ts or datetime.now(timezone.utc), event=str(event),
                         payload=stored)
    state.audit.append(record)
    return record


def write_jsonl(state: Any, path: str) -> str:
    """Write the audit log as append-only JSONL."""
    target = Path(path)
    target.parent.mkdir(parents=True, exist_ok=True)
    with target.open("w", encoding="utf-8") as handle:
        for record in state.audit:
            handle.write(json.dumps(record.to_dict(), sort_keys=True) + "\n")
    return str(target)


def _fmt_deadline(programme: Any) -> str:
    deadline = getattr(programme, "deadline_utc", None)
    if deadline is None:
        return "no deadline captured"
    tz = getattr(programme, "timezone", "Europe/Paris") or "Europe/Paris"
    parts = []
    for zone in ("Africa/Cairo", tz):
        try:
            parts.append(f"{zone}: {to_local(deadline, zone):%Y-%m-%d %H:%M %Z}")
        except Exception:  # pragma: no cover - unknown zone in fixture
            parts.append(f"{zone}: unavailable")
    return " | ".join(parts)


def render_markdown(state: Any, snapshot: Any = None,
                    now_utc: Optional[datetime] = None) -> str:
    """Render audit_report.md: tier banner, scores, citations, overrides, deadlines."""
    lines = ["# Anxiety Fighter — Audit Report", ""]
    tier = int(getattr(state, "fallback_tier", 1) or 1)
    if tier >= 3:
        lines += ["> **[FALLBACK MODE: Deterministic Parser]** — live LLM was "
                  "rate-limited, unavailable or forced off. All rules below were "
                  "extracted by regex/keyword rules, not by a model.", ""]
    lines += [f"- Run id: `{getattr(state, 'run_id', '')}`",
              f"- Generated: {datetime.now(timezone.utc).isoformat()}",
              f"- Citation threshold: `THRESHOLD={THRESHOLD:.2f}`", ""]

    # Which numbers are these? A recorded extraction and a deterministic-parser run of
    # the same rulebook do not agree, so the report says which one it is reporting.
    source = str(getattr(state, "extraction_source", "") or "")
    if source == "fixture-recorded":
        lines += ["> **Extraction provenance: recorded payload.** The rows below are the "
                  "fixture's stored extraction (a model's answer), re-verified against "
                  "their own `[R-xx]` chunks by this run. The published numbers are these. "
                  "A Tier-3 run of the same rulebook does not reach them.", ""]
    elif source:
        lines += [f"> **Extraction provenance: `{source}`.** No stored answer was used; "
                  "every row below came from the run's own extraction, and the rows it "
                  "parsed are `UNCLEAR` until a human or a model assesses them.", ""]

    warning = staleness(snapshot, now_utc) if snapshot is not None else None
    if warning:
        lines += [f"> **{warning}**", ""]

    profile = getattr(state, "profile", None)
    if profile is not None:
        lines += ["## Founder profile", "",
                  f"- {profile.name}, age {profile.age}, {profile.country}, "
                  f"entity: {profile.entity_type}",
                  f"- Team size {profile.team_size}, {profile.hours_available} hrs "
                  f"available, budget {profile.monthly_budget}/month", ""]

    lines += ["## Scorecard", "",
              "| Programme | E | C_gen | C_leg | B_leg | F_prog | Band |",
              "| --- | --- | --- | --- | --- | --- | --- |"]
    scores = getattr(state, "scores", {}) or {}
    for programme in getattr(state, "programmes", []) or []:
        row = scores.get(programme.programme_id, {})
        lines.append(
            f"| {programme.name} | {row.get('E', '—')} | {row.get('C_gen', '—')} | "
            f"{row.get('C_leg', '—')} | {row.get('B_leg', '—')} | "
            f"{row.get('F_prog', '—')} | {row.get('F_low', '—')}–"
            f"{row.get('F_high', '—')} {row.get('band', '')} |")
        if row.get("E") == "NOT_ASSESSED" or row.get("assessed") is False:
            reason = row.get("gate_reason") or "no eligibility rule was extracted"
            reason = reason[0].upper() + reason[1:] if reason else reason
            lines.append(
                f"\n> **Not an assessment.** {reason}. The gate is `NOT_ASSESSED`, not "
                f"`PASS`: nothing below this line was checked against an eligibility rule.\n"
            )
    lines.append("")

    lines += ["## Deadlines", ""]
    for programme in getattr(state, "programmes", []) or []:
        lines.append(f"- **{programme.name}** — raw `{programme.deadline_raw}` → "
                     f"{_fmt_deadline(programme)}")
    lines.append("")

    lines += ["## Citation audit", ""]
    citations = getattr(state, "citations", None) or []
    if not citations:
        lines.append("_No citation rows recorded for this run._")
    for row in citations:
        mark = "verified" if row.get("verified") else "DROPPED"
        lines.append(
            f"- `{row.get('id')}` [{row.get('quote_id')}] **{mark}** — "
            f"overlap {row.get('ratio')} vs {THRESHOLD:.2f} "
            f"({row.get('reason')}) — \"{row.get('verbatim_quote', '')}\"")
    lines.append("")

    checkpoint = getattr(state, "checkpoint", None)
    lines += ["## Human checkpoint", ""]
    if checkpoint is not None and checkpoint.decisions:
        lines += ["| Row | Action | Rationale | Decided (UTC) |",
                  "| --- | --- | --- | --- |"]
        for row_id, decision in sorted(checkpoint.decisions.items()):
            lines.append(f"| {row_id} | {decision.action} | {decision.rationale} | "
                         f"{decision.decided_at_utc.isoformat()} |")
        lines.append("")
    else:
        lines += ["_No row decisions recorded._", ""]
    if checkpoint is not None and not checkpoint.locked:
        lines.append(f"Signed off by **{checkpoint.signed_off_by}** at "
                     f"{checkpoint.signed_off_at.isoformat() if checkpoint.signed_off_at else '—'} "
                     f"(responsibility accepted: {checkpoint.responsibility_checked})")
    else:
        lines.append("**CHECKPOINT LOCKED** — no sign-off recorded.")
    lines.append("")

    lines += ["## Append-only event log", ""]
    for record in getattr(state, "audit", []) or []:
        lines.append(f"- `{record.ts_utc.isoformat()}` **{record.event}** — "
                     f"{json.dumps(record.payload, sort_keys=True)}")
    lines.append("")
    return "\n".join(lines)


def export(state: Any, path: str) -> str:
    """Export the locked state. Guard runs BEFORE any file is opened."""
    assert_unlocked(getattr(state, "checkpoint", None), "export")
    target = Path(path)
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text(state.to_json(), encoding="utf-8")
    return str(target)
