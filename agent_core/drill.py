"""Post-gate skeptical reviewer drill. Locked until the checkpoint is signed off."""
from __future__ import annotations

import os
from typing import Any, Dict, List

from .checkpoint import assert_unlocked
from .models import Evidence, Gate

MAX_GAPS = 3
MIN_QUESTIONS = 6
MAX_QUESTIONS = 8

LEVEL_TEMPLATES = {
    1: ("You claim {row} is satisfied. Point to the exact sentence in [{quote}] "
        "that proves it, and say what document you would attach as evidence."),
    2: ("If a reviewer challenged {row} on [{quote}], what is the weakest part of "
        "your answer, and how would you fix it before the deadline?"),
    3: ("Walk through {row} on [{quote}] as a sceptical funder: what single fact, "
        "if missing, kills this application outright?"),
}


def _gap_rows(state: Any) -> List[Dict[str, Any]]:
    rows: List[Dict[str, Any]] = []
    for programme in getattr(state, "programmes", []) or []:
        for req in programme.requirements:
            if req.evidence is not Evidence.VERIFIED:
                score = float(req.weight) * (1.0 - float(req.evidence.value))
                rows.append({"row_id": req.id, "quote_id": req.quote_id,
                             "programme": programme.name, "gap": score,
                             "weight": req.weight, "text": req.text,
                             "kind": "requirement"})
        for rule in programme.hard_rules:
            if rule.satisfied is not True:
                rows.append({"row_id": rule.id, "quote_id": rule.quote_id,
                             "programme": programme.name, "gap": 3.0,
                             "weight": 3, "text": rule.text, "kind": "hard_rule"})
    rows.sort(key=lambda r: (-r["gap"], r["row_id"]))
    return rows


def build_drill_prompt(state: Any) -> str:
    """Prompt carrying only the top-3 gap rows plus every human override."""
    gaps = _gap_rows(state)[:MAX_GAPS]
    overrides = [d for d in (getattr(state.checkpoint, "decisions", {}) or {}).values()
                 if d.action in ("override", "flag")]
    lines = [
        "You are a sceptical grant reviewer. Ask hard, specific questions about the",
        "weakest evidence rows below. Tag each question Level 1 (factual), Level 2",
        "(strategic) or Level 3 (kill-shot). Cite the [R-xx] rule id for each.",
        "",
        "WEAKEST ROWS:",
    ]
    for gap in gaps:
        lines.append(f"- {gap['row_id']} [{gap['quote_id']}] ({gap['kind']}, "
                     f"weight {gap['weight']}) {gap['text'][:200]}")
    if overrides:
        lines += ["", "HUMAN OVERRIDES TO CHALLENGE:"]
        for decision in overrides:
            lines.append(f"- {decision.row_id}: {decision.action} — {decision.rationale}")
    return "\n".join(lines)


def _deterministic_questions(state: Any) -> List[Dict[str, Any]]:
    gaps = _gap_rows(state)
    overrides = [d for d in (getattr(state.checkpoint, "decisions", {}) or {}).values()
                 if d.action in ("override", "flag")]
    questions: List[Dict[str, Any]] = []

    for gap in gaps[:MAX_GAPS]:
        level = 3 if gap["kind"] == "hard_rule" else (2 if gap["weight"] >= 3 else 1)
        questions.append({
            "level": level,
            "row_id": gap["row_id"],
            "quote_id": gap["quote_id"],
            "question": LEVEL_TEMPLATES[level].format(
                row=gap["row_id"], quote=gap["quote_id"]),
        })

    for decision in overrides[:2]:
        questions.append({
            "level": 3,
            "row_id": decision.row_id,
            "quote_id": next((g["quote_id"] for g in gaps
                              if g["row_id"] == decision.row_id), "R-01"),
            "question": (f"You {decision.action}d {decision.row_id} with the rationale "
                         f"\"{decision.rationale}\". A funder reads that as a gap, not "
                         f"a strength — what is your evidence that it is really closed?"),
        })

    pool = gaps or [{"row_id": "R-01", "quote_id": "R-01", "weight": 3,
                     "kind": "requirement", "text": ""}]
    index = 0
    while len(questions) < MIN_QUESTIONS:
        row = pool[index % len(pool)]
        level = (index % 3) + 1
        questions.append({
            "level": level,
            "row_id": row["row_id"],
            "quote_id": row["quote_id"],
            "question": LEVEL_TEMPLATES[level].format(
                row=row["row_id"], quote=row["quote_id"]),
        })
        index += 1
    return questions[:MAX_QUESTIONS]


def _llm_questions(prompt: str) -> List[Dict[str, Any]]:
    """Optional Tier-1 pass. Returns [] on any failure so the drill never crashes."""
    try:
        from .extract import call_llm  # local import keeps core import graph acyclic
        data, tier = call_llm(prompt, tier=1)
        if tier != 1 or not isinstance(data, dict):
            return []
        raw = data.get("questions") or []
        out = []
        for item in raw[:MAX_QUESTIONS]:
            if isinstance(item, dict) and item.get("question"):
                out.append({"level": int(item.get("level", 1)),
                            "row_id": str(item.get("row_id", "")),
                            "quote_id": str(item.get("quote_id", "UNKNOWN")),
                            "question": str(item["question"])})
        return out
    except Exception:
        return []


def generate_questions(state: Any) -> List[Dict[str, Any]]:
    """6-8 drill questions. Raises CheckpointLocked until sign-off."""
    assert_unlocked(getattr(state, "checkpoint", None), "drill")
    if os.environ.get("GEMINI_API_KEY") or os.environ.get("GROQ_API_KEY"):
        questions = _llm_questions(build_drill_prompt(state))
        if len(questions) >= MIN_QUESTIONS:
            return questions[:MAX_QUESTIONS]
    return _deterministic_questions(state)
