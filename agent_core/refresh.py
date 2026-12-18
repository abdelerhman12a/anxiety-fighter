"""Re-fetch a rulebook, diff it sentence by sentence, and re-score what changed.

The complaint this answers: the forecast runs on the snapshot the founder loaded and
never notices the rulebook changed. Prior tools in this category keep a database
fresh and tell you when it was last checked. This is the honest free version:

* a programme carries its source URL;
* `fetch_rulebook` re-reads that URL over plain HTTP, no key, no login;
* `diff_snapshots` compares the new sentences against the old ones and names the
  [R-xx] ids that were added, removed or reworded;
* `rescore` carries every row over to the new snapshot: a row whose own sentence is
  untouched keeps its evidence, and a row whose sentence changed or vanished goes
  back to the human as UNCLEAR or MISSING, with the reason on the row.

If the fetch fails, returns nothing, or the page cannot be read, that is what the
report says, and the old snapshot stays in place with its age still on screen.
Nothing here claims a page was checked when it was not.
"""
from __future__ import annotations

import html as html_module
import re
import urllib.error
import urllib.parse
import urllib.request
from dataclasses import dataclass, field, replace
from datetime import datetime, timezone
from difflib import SequenceMatcher
from typing import Any, Callable, Dict, List, Mapping, Optional, Sequence

from .ingest import index_rules, split_sentences
from .models import Evidence, Programme
from .scoring import evaluate
from .verify import norm

TIMEOUT_SECONDS = 10
MIN_USEFUL_CHARS = 200
USER_AGENT = ("AnxietyFighter/1.1 (rulebook refresh; +https://github.com/abdelerhman12a/"
              "anxiety-fighter)")

FETCHED = "fetched"
NO_CHANGE = "no change"
CHANGED = "changed"
UNREACHABLE = "unreachable"
NOT_HTTP = "not an http(s) url"
EMPTY = "no readable text"
MANUAL = "manual check only"

_SCRIPT_RE = re.compile(r"<(script|style|noscript)[^>]*>.*?</\1>", re.I | re.S)
_TAG_RE = re.compile(r"<[^>]+>")
_WS_RE = re.compile(r"[ \t\r\f\v]+")


def strip_html(raw: str) -> str:
    """Crude, honest tag stripping: scripts out, tags to spaces, entities decoded.

    A page that builds its rules in JavaScript comes back empty, and the caller says
    so rather than pretending it read the page.
    """
    text = _SCRIPT_RE.sub(" ", str(raw or ""))
    text = re.sub(r"<br\s*/?>|</p>|</div>|</li>|</h[1-6]>", "\n", text, flags=re.I)
    text = _TAG_RE.sub(" ", text)
    text = html_module.unescape(text)
    text = _WS_RE.sub(" ", text)
    return "\n".join(line.strip() for line in text.split("\n") if line.strip())


def fetch_rulebook(url: str, timeout: int = TIMEOUT_SECONDS) -> Dict[str, Any]:
    """GET the URL over plain HTTP. Never raises: the outcome is in `status`."""
    checked_at = datetime.now(timezone.utc)
    target = str(url or "").strip()
    parsed = urllib.parse.urlparse(target)
    if parsed.scheme not in ("http", "https") or not parsed.netloc:
        return {"ok": False, "status": NOT_HTTP, "url": target, "text": "",
                "http_status": None, "checked_at_utc": checked_at,
                "note": "the refresh only reads an http or https address"}
    request = urllib.request.Request(target, headers={"User-Agent": USER_AGENT,
                                                     "Accept": "text/html,text/plain"})
    try:
        with urllib.request.urlopen(request, timeout=timeout) as response:
            raw = response.read(2_000_000).decode("utf-8", errors="replace")
            code = getattr(response, "status", None) or getattr(response, "code", None)
    except urllib.error.HTTPError as exc:
        return {"ok": False, "status": UNREACHABLE, "url": target, "text": "",
                "http_status": int(getattr(exc, "code", 0) or 0), "checked_at_utc": checked_at,
                "note": f"the server answered HTTP {getattr(exc, 'code', '?')}"}
    except (urllib.error.URLError, TimeoutError, OSError, ValueError) as exc:
        return {"ok": False, "status": UNREACHABLE, "url": target, "text": "",
                "http_status": None, "checked_at_utc": checked_at,
                "note": f"could not reach the page ({type(exc).__name__}: {exc})"}
    text = strip_html(raw)
    if len(text) < MIN_USEFUL_CHARS:
        return {"ok": False, "status": EMPTY, "url": target, "text": text,
                "http_status": code, "checked_at_utc": checked_at,
                "note": ("the page answered but carried no readable rule text (it may "
                         "render in JavaScript, which this refresh cannot read)")}
    return {"ok": True, "status": FETCHED, "url": target, "text": text,
            "http_status": code, "checked_at_utc": checked_at, "note": ""}


def _sentences(text: str) -> List[str]:
    return [s for s in split_sentences(text or "") if str(s).strip()]


def diff_snapshots(old_text: str, new_text: str) -> Dict[str, Any]:
    """Sentence-level diff between two rulebook texts, with [R-xx] ids on both sides.

    Both sides are indexed the way `ingest.index_rules` indexes them, so every change
    names the id the panel and the audit already use.
    """
    old_chunks = index_rules(old_text or "")
    new_chunks = index_rules(new_text or "")
    old_norm = [norm(chunk.text) for chunk in old_chunks]
    new_norm = [norm(chunk.text) for chunk in new_chunks]

    added: List[Dict[str, str]] = []
    removed: List[Dict[str, str]] = []
    changed: List[Dict[str, Any]] = []
    unchanged = 0

    matcher = SequenceMatcher(a=old_norm, b=new_norm, autojunk=False)
    for tag, i1, i2, j1, j2 in matcher.get_opcodes():
        if tag == "equal":
            unchanged += i2 - i1
            continue
        if tag == "insert":
            for index in range(j1, j2):
                added.append({"id": new_chunks[index].id, "text": new_chunks[index].text})
            continue
        if tag == "delete":
            for index in range(i1, i2):
                removed.append({"id": old_chunks[index].id, "text": old_chunks[index].text})
            continue
        # replace: pair them up in order, then anything left over is an add or a remove
        pairs = min(i2 - i1, j2 - j1)
        for offset in range(pairs):
            old_chunk = old_chunks[i1 + offset]
            new_chunk = new_chunks[j1 + offset]
            ratio = SequenceMatcher(None, old_norm[i1 + offset],
                                    new_norm[j1 + offset]).ratio()
            changed.append({"old_id": old_chunk.id, "new_id": new_chunk.id,
                            "old_text": old_chunk.text, "new_text": new_chunk.text,
                            "similarity": round(ratio, 3)})
        for index in range(i1 + pairs, i2):
            removed.append({"id": old_chunks[index].id, "text": old_chunks[index].text})
        for index in range(j1 + pairs, j2):
            added.append({"id": new_chunks[index].id, "text": new_chunks[index].text})

    return {"added": added, "removed": removed, "changed": changed,
            "unchanged": unchanged, "old_count": len(old_chunks),
            "new_count": len(new_chunks),
            "changed_ids": [item["old_id"] for item in changed]
            + [item["id"] for item in removed],
            "new_ids": [item["id"] for item in added]
            + [item["new_id"] for item in changed]}


@dataclass
class RefreshReport:
    """What the refresh found, what it did to the scores, and what a human must redo."""

    url: str
    status: str
    checked_at_utc: Optional[datetime] = None
    http_status: Optional[int] = None
    note: str = ""
    old_fetched_at_utc: Optional[datetime] = None
    old_age_days: Optional[float] = None
    changes: Dict[str, Any] = field(default_factory=dict)
    affected_rows: List[Dict[str, str]] = field(default_factory=list)
    score_before: Dict[str, Any] = field(default_factory=dict)
    score_after: Dict[str, Any] = field(default_factory=dict)
    new_programme: Optional[Any] = None
    new_snapshot: Optional[Any] = None
    is_change: bool = False

    def to_dict(self) -> Dict[str, Any]:
        return {
            "url": self.url, "status": self.status,
            "checked_at_utc": (self.checked_at_utc.isoformat()
                               if self.checked_at_utc else None),
            "http_status": self.http_status, "note": self.note,
            "old_fetched_at_utc": (self.old_fetched_at_utc.isoformat()
                                   if self.old_fetched_at_utc else None),
            "old_age_days": self.old_age_days,
            "changes": {key: (list(value) if isinstance(value, list) else value)
                        for key, value in (self.changes or {}).items()},
            "affected_rows": [dict(row) for row in self.affected_rows],
            "score_before": dict(self.score_before),
            "score_after": dict(self.score_after),
            "is_change": bool(self.is_change),
        }


def _age_days(value: Any, now: Optional[datetime]) -> Optional[float]:
    if not isinstance(value, datetime):
        return None
    reference = now or datetime.now(timezone.utc)
    if value.tzinfo is None:
        value = value.replace(tzinfo=timezone.utc)
    return round((reference - value).total_seconds() / 86400.0, 2)


def _carry_rows(programme: Programme, new_chunk_map: Mapping[str, str],
                changed_ids: Sequence[str], removed_ids: Sequence[str]
                ) -> tuple:
    """Move every row onto the new snapshot. A row whose sentence moved goes back to a human."""
    changed = set(str(x) for x in changed_ids)
    removed = set(str(x) for x in removed_ids)
    affected: List[Dict[str, str]] = []

    requirements = []
    for req in list(getattr(programme, "requirements", []) or []):
        quote_id = str(getattr(req, "quote_id", "") or "")
        if quote_id in removed:
            requirements.append(replace(
                req, evidence=Evidence.MISSING,
                note="the rulebook no longer contains this sentence (refresh)"))
            affected.append({"row_id": str(req.id), "quote_id": quote_id,
                             "kind": "requirement", "what": "sentence removed"})
        elif quote_id in changed:
            requirements.append(replace(
                req, evidence=Evidence.UNCLEAR,
                note="the cited sentence changed in the rulebook (refresh)"))
            affected.append({"row_id": str(req.id), "quote_id": quote_id,
                             "kind": "requirement", "what": "sentence reworded"})
        else:
            requirements.append(replace(req))

    hard_rules = []
    for rule in list(getattr(programme, "hard_rules", []) or []):
        quote_id = str(getattr(rule, "quote_id", "") or "")
        if quote_id in removed:
            hard_rules.append(replace(
                rule, satisfied=None,
                unclear_reason="RULE_REMOVED: the rulebook no longer states this"))
            affected.append({"row_id": str(rule.id), "quote_id": quote_id,
                             "kind": "hard rule", "what": "sentence removed"})
        elif quote_id in changed:
            hard_rules.append(replace(
                rule, satisfied=None,
                unclear_reason="RULEBOOK_CHANGED: the cited sentence was reworded"))
            affected.append({"row_id": str(rule.id), "quote_id": quote_id,
                             "kind": "hard rule", "what": "sentence reworded"})
        else:
            hard_rules.append(replace(rule))

    updated = replace(programme, requirements=requirements, hard_rules=hard_rules)
    snapshot = getattr(programme, "snapshot", None)
    if snapshot is not None:
        try:
            setattr(updated, "snapshot", snapshot)
        except Exception:
            pass
    return updated, affected


def _scores(profile: Any, programme: Programme) -> Dict[str, Any]:
    report = evaluate(profile, programme)
    return {"gate": str(getattr(report.get("E"), "value", report.get("E"))),
            "f_prog": round(float(report.get("F_prog", 0.0)), 2),
            "c_gen": round(float(report.get("C_gen", 0.0)), 2),
            "c_leg": round(float(report.get("C_leg", 0.0)), 2)}


def refresh_programme(programme: Programme, profile: Any, url: str = "",
                      snapshot: Any = None,
                      fetch: Optional[Callable[..., Dict[str, Any]]] = None,
                      now_utc: Optional[datetime] = None) -> RefreshReport:
    """Fetch, diff, re-score. Never raises and never invents a change."""
    snapshot_obj = snapshot if snapshot is not None else getattr(programme, "snapshot", None)
    target = str(url or getattr(programme, "source_url", "") or "").strip()
    old_text = str(getattr(snapshot_obj, "raw_text", "")
                   or getattr(programme, "raw_text", "") or "")
    old_fetched = getattr(snapshot_obj, "fetched_at_utc", None)
    report = RefreshReport(
        url=target, status=MANUAL, checked_at_utc=now_utc or datetime.now(timezone.utc),
        old_fetched_at_utc=old_fetched, old_age_days=_age_days(old_fetched, now_utc),
        score_before=_scores(profile, programme))

    if not target:
        report.note = ("this programme carries no source URL, so nothing can be "
                       "re-fetched: add the funder's page address and try again")
        report.score_after = dict(report.score_before)
        return report

    fetcher = fetch or fetch_rulebook
    try:
        result = fetcher(target)
    except Exception as exc:  # a fetcher that raises is still a failed fetch
        result = {"ok": False, "status": UNREACHABLE, "url": target, "text": "",
                  "http_status": None, "checked_at_utc": report.checked_at_utc,
                  "note": f"{type(exc).__name__}: {exc}"}

    report.status = str(result.get("status") or UNREACHABLE)
    report.http_status = result.get("http_status")
    report.note = str(result.get("note") or "")
    report.checked_at_utc = result.get("checked_at_utc") or report.checked_at_utc
    report.score_after = dict(report.score_before)

    if not result.get("ok"):
        report.note = (report.note + " " if report.note else "") + (
            "the old snapshot stays in place"
            + (f" and is {report.old_age_days} day(s) old" if report.old_age_days
               is not None else ""))
        return report

    new_text = str(result.get("text") or "")
    diff = diff_snapshots(old_text, new_text)
    report.changes = diff
    if not diff["added"] and not diff["removed"] and not diff["changed"]:
        report.status = NO_CHANGE
        report.note = ("the page was read and every sentence matches the snapshot: "
                       "no change")
        return report

    report.status = CHANGED
    report.is_change = True
    updated, affected = _carry_rows(programme, {}, diff["changed_ids"],
                                    [item["id"] for item in diff["removed"]])
    report.affected_rows = affected
    report.new_programme = updated
    report.score_after = _scores(profile, updated)
    report.note = (f"{len(diff['changed'])} sentence(s) reworded, "
                   f"{len(diff['removed'])} removed, {len(diff['added'])} added")
    if report.score_after == report.score_before:
        report.note += ("; the score is unchanged because the affected row was "
                        "already with a human, so the sentence moved and the "
                        "verdict did not")
    return report


def render_markdown(report: RefreshReport, programme_name: str = "") -> str:
    """The refresh as a page: what was checked, when, what moved, what it did to the score."""
    lines = [f"# Rulebook refresh{' - ' + programme_name if programme_name else ''}", ""]
    lines += [f"- Source: {report.url or '(none)'}",
              f"- Status: {report.status}",
              f"- Checked: {report.checked_at_utc.isoformat() if report.checked_at_utc else '-'}"]
    if report.old_age_days is not None:
        lines.append(f"- Snapshot age before this check: {report.old_age_days} day(s)")
    if report.note:
        lines.append(f"- Note: {report.note}")
    lines.append("")
    if report.is_change:
        lines += ["## What changed", ""]
        for item in report.changes.get("changed", []):
            lines += [f"- [{item['old_id']}] reworded (similarity {item['similarity']}) "
                      f"to [{item['new_id']}]",
                      f"  - before: {item['old_text']}",
                      f"  - after: {item['new_text']}"]
        for item in report.changes.get("removed", []):
            lines.append(f"- [{item['id']}] removed: {item['text']}")
        for item in report.changes.get("added", []):
            lines.append(f"- [{item['id']}] added: {item['text']}")
        lines.append("")
        lines += ["## What it does to the scores", "",
                  f"- before: gate {report.score_before.get('gate')}, "
                  f"F_prog {report.score_before.get('f_prog')}",
                  f"- after: gate {report.score_after.get('gate')}, "
                  f"F_prog {report.score_after.get('f_prog')}", ""]
        if report.affected_rows:
            lines += ["## Rows a human has to look at again", ""]
            for row in report.affected_rows:
                lines.append(f"- {row['row_id']} [{row['quote_id']}] {row['kind']}: "
                             f"{row['what']}")
            lines.append("")
    lines += ["> A refresh re-reads one page over plain HTTP. It does not crawl, it "
              "does not log in, and it only reports a change it can show you.", ""]
    return "\n".join(lines)
