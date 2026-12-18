"""ui/app.py - Anxiety Fighter, one screen.

    streamlit run ui/app.py

Everything the judge needs in 20 seconds, top to bottom:
    status strip -> 5 scorecard cards -> citation audit -> THE LOCK -> gated tabs.

The lock is the product. Until a named human has reviewed every BLOCKED /
MISSING / UNCLEAR row and signed, the Action Plan, the Gap Drill and the Audit
Export are all gated by agent_core.checkpoint.assert_unlocked, and clicking a
gated action shows the CheckpointLocked guard firing instead of a traceback.

Every import of agent_core goes through demo_replay.core_report(), so if the
core is missing or a symbol is renamed the panel says which symbol and where it
was expected - it never shows a stack trace to a judge.
"""
from __future__ import annotations

import html
import json
import re
import sys
from datetime import datetime, timezone
from pathlib import Path

import streamlit as st

PROJECT_ROOT = Path(__file__).resolve().parents[1]
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

PIPELINE_ERROR: str | None = None
try:
    import demo_replay as pipeline
except Exception as exc:  # pragma: no cover - only if the tree is incomplete
    pipeline = None
    PIPELINE_ERROR = f"{type(exc).__name__}: {exc}"

CAIRO = "Africa/Cairo"
PARIS = "Europe/Paris"

FARIS = {
    "name": "Faris",
    "age": 20,
    "country": "Egypt",
    "entity_type": "unincorporated student team",
    "enrolled_student": True,
    "team_size": 2,
    "hours_available": 10.5,
    "monthly_budget": 0.0,
}

ENTITY_TYPES = [
    "unincorporated student team",
    "sole trader",
    "registered company",
    "university spin-off",
    "NGO / association",
]
DECISION_LABELS = {
    "Confirm Blocker": "confirm",
    "Override with Rationale": "override",
    "Flag for Funder Email": "flag",
}
MIN_RATIONALE = 15

CSS = """
<style>
/* Deterministic Audit Ledger — tokens aligned with .streamlit/config.toml */
.af-masthead {
  display:flex; justify-content:space-between; align-items:flex-end; gap:16px; flex-wrap:wrap;
  padding: 2px 0 14px 0; margin-bottom: 14px;
  border-bottom: 1px solid #1f2937;
}
.af-masthead-main {min-width: 260px; flex: 1 1 420px;}
.af-masthead-title {
  font-size: 25px; font-weight: 760; color: #f1f5f9; margin: 0;
  letter-spacing: -0.015em; line-height: 1.15;
}
.af-masthead-sub {
  font-size: 13px; color: #94a3b8; margin-top: 5px; line-height: 1.45;
}
.af-masthead-sub code {
  font-family: ui-monospace, SFMono-Regular, Menlo, monospace;
  font-size: 12px; color: #cbd5e1; background: #111827;
  border: 1px solid #1f2937; border-radius: 4px; padding: 1px 5px;
}
.af-masthead-meta {
  display:flex; flex-direction:column; align-items:flex-end; gap:5px; text-align:right;
}
.af-masthead-prog {
  font-size: 12.5px; font-weight: 650; color: #e2e8f0;
  font-variant-numeric: tabular-nums;
}
.af-rail {
  display:grid; grid-template-columns:repeat(6, minmax(110px, 1fr));
  background:#111827; border:1px solid #1f2937; border-radius:8px;
  overflow:hidden; margin: 0 0 12px 0;
}
.af-step {
  padding:9px 12px; font-size:11.5px; color:#94a3b8;
  border-right:1px solid #1f2937; border-bottom:2px solid #334155;
  font-variant-numeric: tabular-nums;
}
.af-step:last-child {border-right:none;}
.af-step-idx {
  font-family: ui-monospace, SFMono-Regular, Menlo, monospace;
  font-size:10px; letter-spacing:.08em; color:#64748b; display:block; margin-bottom:2px;
}
.af-step strong {display:block; font-size:11.5px; font-weight:650; color:#f1f5f9; margin-bottom:2px;}
.af-step.done {border-bottom-color:#22c55e;}
.af-step.warn {border-bottom-color:#f59e0b;}
.af-step.bad  {border-bottom-color:#ef4444;}
.af-meta-bar {
  display:flex; flex-wrap:wrap; background:#111827; border:1px solid #1f2937;
  border-radius:8px; overflow:hidden; margin:0 0 14px 0;
}
.af-cell {
  flex:1 1 175px; padding:10px 14px; border-right:1px solid #1f2937;
  font-variant-numeric: tabular-nums;
}
.af-cell:last-child {border-right:none;}
.af-k {
  font-size:10px; letter-spacing:.09em; text-transform:uppercase;
  color:#64748b; font-weight:650;
}
.af-v {font-size:14.5px; font-weight:650; color:#f1f5f9; margin-top:4px; line-height:1.3;}
.af-v small {font-size:11px; font-weight:400; color:#94a3b8;}
.af-card {
  background:#111827; border:1px solid #1f2937; border-top:2px solid #334155;
  border-radius:8px; padding:13px 14px; min-height:118px;
}
.af-lab {
  font-size:10.5px; letter-spacing:.08em; text-transform:uppercase;
  color:#94a3b8; font-weight:650;
}
.af-num {
  font-size:28px; font-weight:750; line-height:1.12; margin-top:7px; color:#f1f5f9;
  font-variant-numeric: tabular-nums; letter-spacing:-0.015em;
}
.af-sub {font-size:11.5px; color:#94a3b8; margin-top:7px; line-height:1.35;}
.ok   {border-top-color:#22c55e;} .ok   .af-num {color:#4ade80;}
.warn {border-top-color:#f59e0b;} .warn .af-num {color:#fbbf24;}
.bad  {border-top-color:#ef4444;} .bad  .af-num {color:#f87171;}
.neutral {border-top-color:#334155;} .neutral .af-num {color:#e2e8f0;}
/* Single elevated surface reserved for the Human Checkpoint Gate */
.af-lock {
  border-radius:10px; padding:16px 20px; margin:8px 0 12px 0; border:1.5px solid;
  box-shadow: 0 8px 24px rgba(0, 0, 0, 0.36);
}
.af-lock.locked {background:#1a0c10; border-color:#ef4444;}
.af-lock.open {background:#071b11; border-color:#22c55e;}
.af-lock h3 {margin:0 0 5px 0; font-size:16.5px; letter-spacing:.03em; color:#f8fafc; font-weight:750;}
.af-lock p {margin:0; color:#cbd5e1; font-size:13px; line-height:1.45;}
.af-progress {height:4px; background:#1f2937; border-radius:4px; overflow:hidden; margin-top:8px;}
.af-progress-fill {height:100%; background:#f59e0b; border-radius:4px; transition:width .2s ease;}
.af-stamp {
  display:inline-block; font-family: ui-monospace, SFMono-Regular, Menlo, monospace;
  font-size:10.5px; font-weight:700; letter-spacing:.05em;
  padding:2px 7px; border-radius:4px; border:1px solid; margin-right:6px;
}
.chip-bad {background:#2a0f14; border-color:#7f1d1d; color:#fca5a5;}
.chip-warn {background:#291c07; border-color:#78350f; color:#fcd34d;}
.chip-ok {background:#072415; border-color:#14532d; color:#86efac;}
.chip-neutral {background:#161e2e; border-color:#334155; color:#cbd5e1;}
.chip-info {background:#0f1f3a; border-color:#1d4ed8; color:#93c5fd;}
.af-quote {
  font-family:ui-monospace, SFMono-Regular, Menlo, monospace; font-size:11.5px;
  color:#cbd5e1; background:#0d1320; border:1px solid #1f2937;
  border-left:2px solid #3b82f6; border-radius:4px; padding:8px 10px; margin-top:6px;
  line-height:1.45;
}
.af-drill-card {
  background:#111827; border:1px solid #1f2937; border-radius:8px;
  padding:13px 16px; margin-bottom:10px;
}
.af-drill-q {font-size:14px; font-weight:550; color:#f1f5f9; margin-top:7px; line-height:1.45;}
.af-verdict {
  border-radius:8px; padding:14px 18px; margin-bottom:12px; border:1px solid;
  font-size:13.5px; line-height:1.45;
}
.af-verdict strong {font-size:15px; display:block; margin-bottom:3px; letter-spacing:.01em;}
.af-verdict.go   {background:#071b11; border-color:#166534; color:#dcfce7;}
.af-verdict.cond {background:#231806; border-color:#92400e; color:#fef3c7;}
.af-verdict.nogo {background:#220b10; border-color:#991b1b; color:#fee2e2;}
</style>
"""


def pipeline_stepper(res: dict) -> None:
    s = res.get("scores") or {}
    gate = str(s.get("gate", "-")).upper()
    tier = (res or {}).get("tier_used", 3)
    degraded = bool((res or {}).get("degraded", True))
    src = (res or {}).get("extraction_source", "")
    locked = bool(pipeline.g(pipeline.g(res.get("state"), "checkpoint"), "locked", default=True))
    snap = res.get("snapshot")
    chunks_n = len(pipeline.g(snap, "chunks", default=[]) or []) if snap else 0
    verified_n = len(res.get("verified_items") or []) or (
        int(s.get("verified_requirements") or 0) + int(s.get("verified_hard_rules") or 0)
    )
    dropped_n = len(res.get("dropped") or [])

    s2_cls = "done" if (src == "fixture-recorded" or (tier == 1 and not degraded)) else "warn"
    s2_txt = "Recorded" if src == "fixture-recorded" else (f"Tier {tier} LLM" if tier == 1 and not degraded else f"Tier {tier} Fallback")
    s4_cls = "bad" if gate == "FAIL" else (
        "warn" if gate in ("CONDITIONAL", "NOT_ASSESSED") else "done")
    s5_cls = "bad" if locked else "done"
    s6_cls = "warn" if locked else "done"

    st.markdown(
        '<div class="af-rail">'
        f'<div class="af-step done"><span class="af-step-idx">01</span><strong>Ingest [R-xx]</strong>{chunks_n or "Indexed"} chunks</div>'
        f'<div class="af-step {s2_cls}"><span class="af-step-idx">02</span><strong>Extract</strong>{s2_txt}</div>'
        f'<div class="af-step done"><span class="af-step-idx">03</span><strong>Verify ({pipeline.threshold():.2f})</strong>{verified_n} kept / {dropped_n} dropped</div>'
        f'<div class="af-step {s4_cls}"><span class="af-step-idx">04</span><strong>Score (Python)</strong>{gate} / F={float(s.get("f_prog") or 0):.1f}</div>'
        f'<div class="af-step {s5_cls}"><span class="af-step-idx">05</span><strong>Human Gate</strong>{"LOCKED" if locked else "SIGNED"}</div>'
        f'<div class="af-step {s6_cls}"><span class="af-step-idx">06</span><strong>Export & Drill</strong>{"Gated" if locked else "Unlocked"}</div>'
        "</div>",
        unsafe_allow_html=True,
    )


# --------------------------------------------------------------------------- #
# small render helpers
# --------------------------------------------------------------------------- #
def tone_for_gate(gate: str) -> str:
    return {"PASS": "ok", "CONDITIONAL": "warn", "FAIL": "bad",
            "NOT_ASSESSED": "warn"}.get(str(gate).upper(), "neutral")


def card(label: str, value: str, sub: str = "", tone: str = "neutral") -> str:
    return (
        f'<div class="af-card {tone}"><div class="af-lab">{label}</div>'
        f'<div class="af-num">{value}</div><div class="af-sub">{sub}</div></div>'
    )


def cell(label: str, value: str, sub: str = "") -> str:
    extra = f"<br><small>{sub}</small>" if sub else ""
    return f'<div class="af-cell"><div class="af-k">{label}</div><div class="af-v">{value}{extra}</div></div>'


def chip(text: str, tone: str = "neutral") -> str:
    return f'<span class="af-stamp chip-{tone}">{text}</span>'


def widget_key(prefix: str, row_id: str) -> str:
    return f"{prefix}_{re.sub(r'[^A-Za-z0-9_-]', '_', str(row_id))}"


def tier_badge(result: dict | None) -> tuple[str, str]:
    """(badge html, tone). Says where the extraction came from, not only the tier."""
    if (result or {}).get("extraction_source") == "fixture-recorded":
        return (
            chip("RECORDED EXTRACTION - offline replay, re-verified by the core", "neutral"),
            "neutral",
        )
    tier = (result or {}).get("tier_used", 3)
    degraded = (result or {}).get("degraded", True)
    if tier == 1 and not degraded:
        return chip("TIER 1 - FREE-TIER LLM", "ok"), "ok"
    if tier == 2:
        return chip("TIER 2 - LOCAL OLLAMA", "warn"), "warn"
    return chip("FALLBACK MODE: DETERMINISTIC PARSER (live LLM rate-limited)", "warn"), "warn"


def render_core_missing(report: dict) -> None:
    st.title("Anxiety Fighter")
    st.error(
        "The deterministic core (agent_core/) is not importable yet, so the panel is "
        "showing this message instead of a traceback. No data was lost."
    )
    st.markdown("**Missing from the contract:**")
    for item in report.get("missing", []):
        st.markdown(f"- `{item}`")
    st.markdown("**Symbols this panel expects** (agent_core must provide them):")
    st.code(
        "\n".join(
            f"{module}: {', '.join(names)}" for module, names in report.get("required", {}).items()
        ),
        language="text",
    )
    st.caption(
        "Fix: drop the built agent_core/ package next to ui/ (or on PYTHONPATH) and rerun "
        "`streamlit run ui/app.py`. The panel and the offline replay share one code path."
    )


# --------------------------------------------------------------------------- #
# sidebar
# --------------------------------------------------------------------------- #
def sidebar_profile() -> dict:
    st.sidebar.markdown("### Founder profile")
    with st.sidebar.form("profile_form", border=False):
        name = st.text_input("Name", value=st.session_state.get("p_name", FARIS["name"]))
        c1, c2 = st.columns(2)
        age = c1.number_input("Age", min_value=0, max_value=99,
                              value=int(st.session_state.get("p_age", FARIS["age"])))
        team_size = c2.number_input("Team size", min_value=1, max_value=50,
                                    value=int(st.session_state.get("p_team", FARIS["team_size"])))
        country = st.text_input("Country", value=st.session_state.get("p_country", FARIS["country"]))
        entity_type = st.selectbox(
            "Entity type", ENTITY_TYPES,
            index=ENTITY_TYPES.index(
                st.session_state.get("p_entity", FARIS["entity_type"])
            ) if st.session_state.get("p_entity", FARIS["entity_type"]) in ENTITY_TYPES else 0,
        )
        enrolled = st.checkbox("Enrolled student", value=bool(st.session_state.get("p_enrolled", True)))
        c3, c4 = st.columns(2)
        hours = c3.number_input("Hours available", min_value=0.0, max_value=200.0, step=0.5,
                                value=float(st.session_state.get("p_hours", FARIS["hours_available"])))
        budget = c4.number_input("Monthly budget (EUR)", min_value=0.0, max_value=10000.0, step=50.0,
                                 value=float(st.session_state.get("p_budget", FARIS["monthly_budget"])))
        submitted = st.form_submit_button("Save profile", use_container_width=True)

    if submitted:
        st.session_state.update(
            p_name=name, p_age=int(age), p_team=int(team_size), p_country=country,
            p_entity=entity_type, p_enrolled=bool(enrolled), p_hours=float(hours),
            p_budget=float(budget),
        )
    return {
        "name": st.session_state.get("p_name", FARIS["name"]),
        "age": int(st.session_state.get("p_age", FARIS["age"])),
        "country": st.session_state.get("p_country", FARIS["country"]),
        "entity_type": st.session_state.get("p_entity", FARIS["entity_type"]),
        "enrolled_student": bool(st.session_state.get("p_enrolled", FARIS["enrolled_student"])),
        "team_size": int(st.session_state.get("p_team", FARIS["team_size"])),
        "hours_available": float(st.session_state.get("p_hours", FARIS["hours_available"])),
        "monthly_budget": float(st.session_state.get("p_budget", FARIS["monthly_budget"])),
        "evidence_items": {},
    }


def sidebar_source(fixtures: list[dict]) -> dict | None:
    st.sidebar.markdown("### Programme")
    labels = [f"{f.get('name')}  ({f.get('programme_id')})" for f in fixtures]
    labels.append("Paste raw rulebook")
    choice = st.sidebar.selectbox("Rulebook source", labels, index=0 if labels else None)

    if choice == "Paste raw rulebook":
        text = st.sidebar.text_area("Rulebook text", height=220, placeholder="Paste the funder's rules verbatim...")
        url = st.sidebar.text_input("Source URL", value="https://")
        deadline_raw = st.sidebar.text_input("Deadline as written", value="")
        tz = st.sidebar.selectbox("Timezone hint", ["", "Europe/Paris", "Africa/Cairo", "UTC", "America/Los_Angeles"])
        record = {
            "programme_id": "pasted-" + datetime.now(timezone.utc).strftime("%Y%m%d%H%M%S"),
            "name": (url.rstrip("/").split("/")[-1] or "Pasted rulebook") if url else "Pasted rulebook",
            "source_url": url,
            "raw_text": text,
            "deadline_raw": deadline_raw,
            "timezone": tz or None,
            "fetched_at_utc": datetime.now(timezone.utc).isoformat(),
            "rubric_inputs": {
                "v_noncash": float(st.session_state.get("r_v", 50.0)),
                "a_theme": float(st.session_state.get("r_a", 50.0)),
                "u_odds": float(st.session_state.get("r_u", 50.0)),
                "hours_required": float(st.session_state.get("r_h", 12.0)),
            },
            "expected_worked_profile_overrides": {},
        }
        return record if text.strip() else None

    index = labels.index(choice)
    return fixtures[index] if index < len(fixtures) else None


def sidebar_controls(fixtures: list[dict]) -> tuple[dict | None, bool]:
    record = sidebar_source(fixtures)
    st.sidebar.markdown("### Demo controls")
    force_fallback = st.sidebar.toggle(
        "Simulate 429 / force Tier-3 fallback",
        value=st.session_state.get("force_fallback", False),
        help="Off: a fixture replays its recorded extraction (the published numbers). "
             "On: extraction skips that payload and runs the deterministic parser, so the "
             "badge flips to FALLBACK MODE and the numbers are the model-free ones. That "
             "is the live proof the product survives a rate-limited LLM.",
    )
    st.session_state["force_fallback"] = force_fallback
    with st.sidebar.expander("Judging rubric inputs (human-set)", expanded=False):
        st.slider("v_noncash", 0.0, 100.0, float(st.session_state.get("r_v", 50.0)), 5.0, key="r_v")
        st.slider("a_theme", 0.0, 100.0, float(st.session_state.get("r_a", 50.0)), 5.0, key="r_a")
        st.slider("u_odds", 0.0, 100.0, float(st.session_state.get("r_u", 50.0)), 5.0, key="r_u")
        st.number_input("hours_required", 0.0, 200.0, float(st.session_state.get("r_h", 12.0)),
                        1.0, key="r_h")
        st.caption(
            "Used for a pasted rulebook. The four CC0 fixtures carry their own rubric_inputs "
            "so their published scores reproduce exactly."
        )
    return record, force_fallback


def sidebar_state_io() -> None:
    st.sidebar.markdown("### Run state (no database)")
    state = st.session_state.get("af_state")
    if state is not None and pipeline is not None:
        try:
            payload = state.to_json() if hasattr(state, "to_json") else json.dumps(state)
            if not isinstance(payload, str):
                payload = json.dumps(payload, indent=2)
            st.sidebar.download_button(
                "Download state.json", payload, file_name="state.json", mime="application/json",
                use_container_width=True,
            )
        except Exception as exc:
            st.sidebar.caption(f"state.json unavailable: {type(exc).__name__}")
    uploaded = st.sidebar.file_uploader("Resume a run: upload state.json", type=["json"])
    if uploaded is not None and pipeline is not None:
        try:
            text = uploaded.getvalue().decode("utf-8")
            cls = pipeline.core("SessionState")
            state = cls.from_json(text) if hasattr(cls, "from_json") else cls(**json.loads(text))
            # An uploaded state.json is untrusted input: `locked: false` in the file proves
            # nothing unless the signer, the timestamp, the responsibility flag and a
            # decision for every pending row are all present. Otherwise the lock goes back
            # on and a human signs again.
            problems = pipeline.verify_signoff_state(state)
            st.session_state["af_state"] = state
            st.session_state["af_result"] = res_from_state(state)
            if problems:
                st.session_state["af_note"] = (
                    "run resumed from state.json - RE-LOCKED: the file claimed a sign-off "
                    "it cannot support (" + "; ".join(problems) + ")"
                )
                st.sidebar.warning(
                    "Re-locked on resume. This state.json claims the checkpoint was signed "
                    "off, but " + "; ".join(problems) + ". Sign again to unlock."
                )
            else:
                st.session_state["af_note"] = "run resumed from state.json"
                st.sidebar.success("Run resumed.")
        except Exception as exc:
            st.sidebar.error(f"Could not read that state.json: {type(exc).__name__}: {exc}")


def display_scores(raw: dict, programme_id: str = "") -> dict:
    """The panel's score dict, from either shape a saved run can carry.

    A state written by this panel or the demo keys `scores` by programme id and holds
    the core's own `evaluate()` report (that is what the audit renderer reads); a state
    written by the OpenBot adapter holds the flat display dict with a `_profile_hash`.
    Both resume here.
    """
    if not isinstance(raw, dict) or not raw:
        return {}
    if "gate" in raw or "f_prog" in raw:
        return dict(raw)
    row = raw.get(str(programme_id)) if programme_id else None
    if row is None:
        for value in raw.values():
            if isinstance(value, dict) and ("gate" in value or "f_prog" in value):
                row = value
                break
    if not isinstance(row, dict):
        return {}
    rubric = row.get("rubric_inputs") or {}
    return {
        "programme_id": row.get("programme_id", programme_id),
        "gate": row.get("E", "-"),
        "gate_reason": row.get("gate_reason", ""),
        "assessed": row.get("assessed", True),
        "c_gen": row.get("C_gen", 0.0),
        "b_gen": row.get("gen_no_blocker"),
        "c_leg": row.get("C_leg", 0.0),
        "b_leg": bool(row.get("B_leg")),
        "t_feas": row.get("T_feas", 0.0),
        "v_noncash": rubric.get("v_noncash"),
        "a_theme": rubric.get("a_theme"),
        "u_odds": rubric.get("u_odds"),
        "hours_required": rubric.get("hours_required"),
        "f_prog": row.get("F_prog", 0.0),
        "f_low": row.get("F_low"),
        "f_high": row.get("F_high"),
        "band": row.get("band", "-"),
        "failing_hard_rules": list(row.get("gate_rows") or []),
    }


def res_from_state(state) -> dict:
    """Rebuild a display record from a SessionState alone (resume path)."""
    raw_scores = pipeline.g(state, "scores", default={}) or {}
    programmes = pipeline.g(state, "programmes", default=[]) or []
    programme = programmes[0] if programmes else None
    programme_id = str(pipeline.g(programme, "programme_id", "id", default="") or "")
    scores = display_scores(raw_scores, programme_id)
    scores.setdefault(
        "verified_requirements", len(pipeline.g(programme, "requirements", default=[]) or [])
    )
    scores.setdefault(
        "verified_hard_rules", len(pipeline.g(programme, "hard_rules", default=[]) or [])
    )
    scores.setdefault("tier_used", pipeline.g(state, "fallback_tier", default=3))
    scores.setdefault("degraded", True)
    deadline_utc = pipeline.to_utc(pipeline.g(programme, "deadline_utc"))
    hours_left = float(scores.get("hours_left") or 0.0)
    if not hours_left and deadline_utc is not None:
        try:
            hours_left = float(pipeline.core("hours_remaining")(deadline_utc))
        except Exception:
            hours_left = 0.0
    scores["hours_left"] = hours_left
    stale = None
    snapshot_obj = pipeline.g(programme, "snapshot")
    if snapshot_obj is not None:
        try:
            stale = pipeline.call_with(pipeline.core("staleness"), snapshot_obj)
        except Exception:
            stale = None
    return {
        "state": state,
        "programme": programme,
        "scores": scores,
        "record": {},
        "verified_requirements": [],
        "verified_hard_rules": [],
        "verified_items": [],
        "dropped": [],
        "blockers": [],
        "tier_used": scores.get("tier_used", 3),
        "degraded": scores.get("degraded", True),
        "warnings": [
            "resumed from state.json: scores and the checkpoint are restored, the citation "
            "tables and the extraction source are not stored in the state file"
        ],
        "deadline": {
            "raw": pipeline.g(programme, "deadline_raw", default=""),
            "status": "OK" if deadline_utc else "UNKNOWN",
            "utc": deadline_utc,
            "cairo": pipeline.fmt_local(deadline_utc, CAIRO),
            "paris": pipeline.fmt_local(deadline_utc, PARIS),
            "hours_left": float(scores.get("hours_left") or 0.0),
            "stale": stale,
        },
    }


# --------------------------------------------------------------------------- #
# 1. status strip
# --------------------------------------------------------------------------- #
def status_strip(res: dict) -> None:
    d = res.get("deadline") or {}
    ok_status = str(d.get("status", "OK")).upper() == "OK"

    if ok_status:
        cairo, paris = d.get("cairo") or "-", d.get("paris") or "-"
    else:
        cairo = paris = f"{d.get('status')} - needs a human"

    hours = d.get("hours_left")
    hours_text = f"{float(hours):.1f} h" if hours is not None else "-"
    stale = d.get("stale")
    if stale:
        stale_cell = (
            '<div class="af-cell"><div class="af-k">Snapshot</div>'
            '<div class="af-v" style="color:#fbbf24">STALE DATA WARNING'
            f"<br><small>{stale}</small></div></div>"
        )
    else:
        stale_cell = cell("Snapshot", "fresh", "&lt;= 7 days old")
    badge_html, _ = tier_badge(res)

    st.markdown(
        '<div class="af-meta-bar">'
        + cell("Deadline / Cairo", cairo, f"as written: {d.get('raw') or '-'}")
        + cell("Deadline / Paris", paris, "DST-safe zoneinfo conversion")
        + cell("Hours remaining", hours_text, "floored at 0")
        + stale_cell
        + '<div class="af-cell"><div class="af-k">Execution tier</div>'
        + f'<div class="af-v">{badge_html}</div></div>'
        + "</div>",
        unsafe_allow_html=True,
    )
    if not ok_status:
        st.warning(
            f"Deadline status is {d.get('status')}. The core refuses to guess a missing year or "
            "timezone, so no Cairo/Paris conversion is shown. Confirm it against the official page."
        )


# --------------------------------------------------------------------------- #
# 2. scorecard
# --------------------------------------------------------------------------- #
def scorecard(res: dict) -> None:
    s = res.get("scores") or {}
    gate = str(s.get("gate", "-")).upper()
    assessed = bool(s.get("assessed", True))
    gate_reason = str(s.get("gate_reason", "") or "")
    c_gen = s.get("c_gen")
    c_leg = s.get("c_leg")
    b_leg = bool(s.get("b_leg"))
    f_prog = s.get("f_prog")
    f_low, f_high = s.get("f_low"), s.get("f_high")
    band = str(s.get("band", "-"))

    gate_sub = (
        f"{s.get('verified_hard_rules', 0)} hard rules verified"
        + (f" / {len(s.get('failing_hard_rules') or [])} failing"
           if s.get("failing_hard_rules") else "")
        if assessed else
        "no eligibility rule was extracted: this is NOT an assessment"
    )

    cols = st.columns(5)
    cols[0].markdown(
        card(
            "Eligibility gate",
            gate,
            gate_sub,
            tone_for_gate(gate),
        ),
        unsafe_allow_html=True,
    )
    cols[1].markdown(
        card(
            "C_gen",
            f"{float(c_gen):.2f}%" if c_gen is not None else "-",
            "general compliance" + (" / B_gen open" if s.get("b_gen") else ""),
            "ok" if (c_gen is not None and float(c_gen) >= 70)
            else "warn" if c_gen is not None else "neutral",
        ),
        unsafe_allow_html=True,
    )
    cols[2].markdown(
        card(
            "C_leg",
            f"{float(c_leg):.2f}%" if c_leg is not None else "-",
            "B_leg BLOCKER: a weight-3 legal rule is not verified" if b_leg
            else "legal compliance clear",
            "bad" if b_leg else ("ok" if c_leg is not None else "neutral"),
        ),
        unsafe_allow_html=True,
    )
    cols[3].markdown(
        card(
            "F_prog",
            f"{float(f_prog):.2f}" if f_prog is not None else "-",
            "out of 100 / gate-weighted (FAIL=0, CONDITIONAL x0.7)",
            "bad" if (f_prog is not None and float(f_prog) <= 0.0) else "neutral",
        ),
        unsafe_allow_html=True,
    )
    band_text = (
        f"[{float(f_low):.1f}, {float(f_high):.1f}]"
        if f_low is not None and f_high is not None else "-"
    )
    cols[4].markdown(
        card("Confidence band", band_text, band,
             "warn" if "AMBIG" in band.upper() else "ok"),
        unsafe_allow_html=True,
    )
    if not assessed:
        st.warning(
            f"Eligibility was not assessed ({gate}). {gate_reason.capitalize()}. "
            "Nothing above is a pass: fix the rulebook text, or read the eligibility "
            "rules yourself and flag the rows before acting."
        )


# --------------------------------------------------------------------------- #
# 3. citation audit
# --------------------------------------------------------------------------- #
def _overlap(item, smap: dict):
    quote = pipeline.g(item, "verbatim_quote", "quote", "quote_text", default="") or ""
    qid = str(pipeline.g(item, "quote_id", default=""))
    source = smap.get(qid, "")
    if not quote or not source:
        return None
    try:
        return float(pipeline.core("overlap_ratio")(quote, source))
    except Exception:
        return None


def citation_audit(res: dict) -> None:
    threshold = pipeline.threshold()
    # The wrappers carry verbatim_quote and the measured overlap ratio; the core models
    # behind them carry the text and evidence. Resumed runs have neither, so the score
    # rows are used instead of an empty table.
    verified = list(res.get("verified_items") or [])
    if not verified:
        verified = list(res.get("verified_requirements") or []) + list(
            res.get("verified_hard_rules") or []
        )
    dropped = list(res.get("dropped") or [])
    snapshot_obj = res.get("snapshot")
    smap = pipeline.source_map(snapshot_obj) if snapshot_obj is not None else {}

    st.caption(
        f"Every extracted item must point at its own [R-xx] chunk: THRESHOLD = {threshold:.2f} "
        "overlap, or a verbatim substring of 15+ characters inside that exact chunk. Anything "
        "that fails is dropped here and never reaches the scorecard."
    )
    left, right = st.columns(2)
    with left:
        st.markdown(f"**Verified** {chip(str(len(verified)), 'ok')}", unsafe_allow_html=True)
        if verified:
            rows = []
            for wrapper in verified:
                item = pipeline.as_requirement(wrapper) or wrapper
                ratio = _overlap(wrapper, smap)
                rows.append(
                    {
                        "quote": pipeline.g(item, "quote_id", default="UNKNOWN"),
                        "overlap": f"{ratio:.2f}" if ratio is not None else "pass",
                        "evidence": pipeline.enum_value(pipeline.g(item, "evidence"), "VERIFIED"),
                        "text": str(pipeline.g(item, "text", default=""))[:90],
                    }
                )
            st.dataframe(rows, use_container_width=True, hide_index=True)
        else:
            st.info("No verified items in this run.")
    with right:
        st.markdown(
            f"**Dropped / flagged** {chip(str(len(dropped)), 'bad')}", unsafe_allow_html=True
        )
        if dropped:
            rows = []
            for wrapper in dropped:
                item = pipeline.as_requirement(wrapper) or wrapper
                rows.append(
                    {
                        "quote": pipeline.g(item, "quote_id", default="UNKNOWN"),
                        "reason": pipeline.g(wrapper, "reason", default="UNVERIFIED_EXTRACTION"),
                        "text": str(pipeline.g(item, "text", default=""))[:90],
                    }
                )
            st.dataframe(rows, use_container_width=True, hide_index=True)
            st.caption(
                "UNVERIFIED_EXTRACTION: the quote could not be located in the rulebook, so the "
                "item is not scored."
            )
        else:
            st.success("No hallucinations to drop in this run.")


# --------------------------------------------------------------------------- #
# 4. the lock
# --------------------------------------------------------------------------- #
def lock_guard(action: str, res: dict, what: str) -> None:
    """Show the CheckpointLocked guard actually firing for a gated action."""
    checkpoint = pipeline.g(res.get("state"), "checkpoint")
    proof = pipeline.guard_proof(checkpoint, action)
    st.markdown(
        '<div class="af-lock locked"><h3>CHECKPOINT LOCKED</h3>'
        f"<p>{what} is gated. Review every BLOCKED / MISSING / UNCLEAR row above, give a "
        f"rationale of at least {MIN_RATIONALE} characters for any Override or Flag, and sign "
        "off to unlock it.</p></div>",
        unsafe_allow_html=True,
    )
    if proof.get("blocked"):
        st.code(
            f"assert_unlocked(checkpoint, '{action}')\n"
            f"  -> {proof['type']}: {proof['error']}",
            language="text",
        )
    else:
        st.warning(
            "assert_unlocked did not block this action. That is a core bug, not a permission: "
            "report it rather than trusting the result."
        )
    if st.button(f"Try '{action}' anyway (proves the guard)", key=f"guard_proof_{action}"):
        st.error(f"{proof['type']}: {proof['error']}")


def checkpoint_panel(res: dict) -> bool:
    """Render the human checkpoint. Returns True while locked."""
    state = res.get("state")
    checkpoint = pipeline.g(state, "checkpoint")
    if not pipeline.g(checkpoint, "locked", default=True):
        problems = pipeline.verify_signoff_state(state)
        if problems:
            st.error(
                "Re-locked: this checkpoint claims a sign-off it cannot support ("
                + "; ".join(problems) + "). A human has to sign again."
            )
    locked = bool(pipeline.g(checkpoint, "locked", default=True))
    rows = pipeline.pending_rows(
        state, fallback=res.get("blockers"), warnings=res.setdefault("warnings", [])
    )

    if not locked:
        st.markdown(
            '<div class="af-lock open"><h3>CHECKPOINT SIGNED</h3>'
            f"<p>Signed by <b>{pipeline.g(checkpoint, 'signed_off_by', default='-')}</b> at "
            f"{pipeline.iso(pipeline.g(checkpoint, 'signed_off_at'))}. Action Plan, Gap Drill "
            "and Audit Export are unlocked, and the sign-off is in the append-only audit "
            "log.</p></div>",
            unsafe_allow_html=True,
        )
        decisions = pipeline.g(checkpoint, "decisions", default={}) or {}
        if decisions:
            table = []
            for row_id, decision in decisions.items():
                table.append(
                    {
                        "row": row_id,
                        "action": pipeline.enum_value(pipeline.g(decision, "action"), "-"),
                        "rationale": pipeline.g(decision, "rationale", default="") or "",
                        "decided_at": pipeline.iso(pipeline.g(decision, "decided_at_utc")),
                    }
                )
            st.dataframe(table, use_container_width=True, hide_index=True)
        return False

    st.markdown(
        '<div class="af-lock locked"><h3>CHECKPOINT LOCKED - HUMAN DECISION REQUIRED</h3>'
        "<p>Review all BLOCKED / MISSING / UNCLEAR rows, provide a rationale of at least "
        f"{MIN_RATIONALE} characters for every Override or Flag, and sign off to unlock the "
        "Action Plan, the Gap Drill and the Audit Export. No bot can do this: checkpoint, "
        "audit and export are not in the bot tool surface.</p></div>",
        unsafe_allow_html=True,
    )

    if not rows:
        st.info(
            "The core reports no pending rows for this run, so there is nothing to override: "
            "sign off to record that a human read the scorecard."
        )
        if res.get("blockers"):
            st.dataframe(res["blockers"], use_container_width=True, hide_index=True)
    else:
        decided_overrides = sum(
            1 for r in rows
            if st.session_state.get(widget_key("act", r["row_id"]), "Confirm Blocker") == "Confirm Blocker"
            or len(str(st.session_state.get(widget_key("rat", r["row_id"]), "")).strip()) >= MIN_RATIONALE
        )
        pct = int(100 * decided_overrides / len(rows)) if rows else 100
        st.markdown(
            f"**Pending rows requiring decision:** {len(rows)} "
            f"({decided_overrides}/{len(rows)} ready for sign-off)"
            f'<div class="af-progress"><div class="af-progress-fill" style="width:{pct}%"></div></div>',
            unsafe_allow_html=True,
        )

    smap = pipeline.source_map(res.get("snapshot")) if res.get("snapshot") is not None else {}
    for row in rows:
        row_id = row["row_id"]
        status = str(row.get("status", "PENDING")).upper()
        tone = {"BLOCKED": "bad", "MISSING": "bad", "UNCLEAR": "warn"}.get(status, "neutral")
        qid = str(row.get("quote_id", "UNKNOWN") or "UNKNOWN")
        src_sentence = smap.get(qid, "")
        with st.container(border=True):
            left, right = st.columns([3, 2])
            with left:
                st.markdown(
                    chip(status, tone)
                    + chip(str(row.get("kind", "")).upper() or "ROW", "neutral")
                    + f" **`{row_id}`** / `{qid}`",
                    unsafe_allow_html=True,
                )
                st.markdown(str(row.get("label", "")))
                if src_sentence:
                    st.markdown(
                        f'<div class="af-quote">[{qid}] {src_sentence}</div>',
                        unsafe_allow_html=True,
                    )
                if row.get("detail"):
                    st.caption(str(row["detail"]))
            with right:
                label = st.radio(
                    "Decision",
                    list(DECISION_LABELS),
                    key=widget_key("act", row_id),
                    label_visibility="collapsed",
                )
            if label != "Confirm Blocker":
                rationale = st.text_input(
                    f"Rationale for `{row_id}` (min {MIN_RATIONALE} chars)",
                    key=widget_key("rat", row_id),
                )
                length = len(rationale.strip())
                if length < MIN_RATIONALE:
                    st.error(
                        f"RationaleTooShort: {length}/{MIN_RATIONALE} characters. An override or "
                        "a funder email needs a real reason on the record."
                    )
                else:
                    st.success(f"Rationale accepted ({length} characters).")

    st.divider()
    signer = st.text_input("Your name (written into the audit log)", key="signer_name")
    responsibility = st.checkbox(
        "I take responsibility for this decision", key="responsibility_checked"
    )
    ready = bool(signer.strip()) and responsibility
    if not ready:
        st.caption("Enter your name and tick the responsibility box to enable sign-off.")

    if st.button("Unlock & Sign Off", type="primary", disabled=not ready, use_container_width=True):
        decisions = []
        for row in rows:
            row_id = row["row_id"]
            label = st.session_state.get(widget_key("act", row_id), "Confirm Blocker")
            rationale = st.session_state.get(widget_key("rat", row_id), "")
            decisions.append((row_id, DECISION_LABELS[label], rationale))
        applied = pipeline.apply_decisions(state, decisions)
        failed = [d for d in applied["decisions"] if not d["ok"]]
        if failed:
            for item in failed:
                st.error(f"{item['row_id']}: {item['error']}")
        else:
            try:
                info = pipeline.sign_off_state(state, signer.strip(), responsibility_checked=True)
                st.session_state["af_state"] = state
                st.session_state["af_note"] = (
                    f"signed off by {info.get('signed_off_by')} at "
                    f"{pipeline.iso(info.get('signed_off_at'))}"
                )
                st.rerun()
            except Exception as exc:
                st.error(f"{type(exc).__name__}: {exc}")
    return True


# --------------------------------------------------------------------------- #
# 5. gated tabs
# --------------------------------------------------------------------------- #
SCENARIO_KEYS = ("now", "blockers_resolved", "best_case")


def _scenario_pairs(scenario) -> list:
    """The three scenario scores as cards. Anything else in the dict (the `blockers`
    id list, say) is not a score and must never render as one."""
    if scenario is None:
        return []
    if isinstance(scenario, dict):
        return [
            (str(key).replace("_", " "), scenario[key])
            for key in SCENARIO_KEYS
            if isinstance(scenario.get(key), (int, float))
        ]
    if isinstance(scenario, (tuple, list)) and len(scenario) == 3:
        return list(zip(["now", "blockers resolved", "best case"], scenario))
    pairs = [
        (name.replace("_", " "), pipeline.g(scenario, name))
        for name in ("now", "blockers_resolved", "best_case")
    ]
    return [(name, value) for name, value in pairs if value is not None]


def action_plan_tab(res: dict) -> None:
    if pipeline.g(pipeline.g(res.get("state"), "checkpoint"), "locked", default=True):
        lock_guard("verdict", res, "The Action Plan and Scenario Forecast")
        return
    forecast = pipeline.forecast_for(res["state"], res)
    scores = res.get("scores") or {}
    gate = str(scores.get("gate", "-")).upper()
    b_leg = bool(scores.get("b_leg"))
    ev_val = forecast.get("ev")
    if gate == "NOT_ASSESSED":
        reason = html.escape(str(scores.get("gate_reason", "") or ""))
        st.markdown(
            '<div class="af-verdict cond"><strong>NOT ASSESSED — NO VERDICT EITHER WAY</strong>'
            f'{reason.capitalize() if reason else "No eligibility rule was extracted"}. '
            'Nothing here is a pass: fix the rulebook text, or read the eligibility rules '
            'yourself and flag the rows before acting.</div>',
            unsafe_allow_html=True,
        )
    elif gate == "FAIL" or (isinstance(ev_val, (int, float)) and ev_val < 0):
        st.markdown(
            '<div class="af-verdict nogo"><strong>NO-GO — DO NOT SPEND DRAFTING HOURS</strong>'
            'Deterministic gate failed or expected value is negative. Save your hours for an eligible programme.</div>',
            unsafe_allow_html=True,
        )
    elif gate == "CONDITIONAL" or b_leg:
        st.markdown(
            '<div class="af-verdict cond"><strong>CONDITIONAL — RESOLVE BLOCKERS BEFORE SUBMITTING</strong>'
            'Address open legal/compliance blockers (B_leg or UNCLEAR rules) in priority order below before final submission.</div>',
            unsafe_allow_html=True,
        )
    else:
        st.markdown(
            '<div class="af-verdict go"><strong>GO — PROCEED TO SUBMISSION</strong>'
            'Hard eligibility gate passed and no legal blocker remains unresolved.</div>',
            unsafe_allow_html=True,
        )
    resolved_ids = forecast.get("resolved_ids") or []
    if resolved_ids:
        st.markdown(
            f"**Resolvable blockers:** {len(resolved_ids)} "
            f"({', '.join(f'`{row}`' for row in resolved_ids)}) - closing these is what "
            "moves the fit from `now` to `blockers resolved`."
        )
    elif forecast.get("resolved") is not None:
        st.markdown("**Resolvable blockers:** 0 - nothing is open on this run.")
    pairs = _scenario_pairs(forecast.get("scenarios"))
    if pairs:
        cols = st.columns(len(pairs))
        for col, (name, value) in zip(cols, pairs):
            shown = f"{float(value):.2f}" if isinstance(value, (int, float)) else str(value)
            card_tone = "neutral" if name == "now" else ("ok" if isinstance(value, (int, float)) and value > 0 else "bad")
            col.markdown(card(name, shown, "F_prog under this scenario", card_tone), unsafe_allow_html=True)
    else:
        st.info("Scenario forecast unavailable from the core for this run.")
    ev = forecast.get("ev")
    if ev is not None:
        scores = res.get("scores") or {}
        st.markdown(
            f"**EV of applying** `ev_of_applying(fit={scores.get('f_prog')}, "
            f"hours_required={scores.get('hours_required')}, p_win=0.05)` = `{ev}`"
        )
        st.caption("ESTIMATE: p_win = 0.05 is a stated prior, not a measured win rate.")
    for warning in forecast.get("warnings") or []:
        st.caption(f"core note: {warning}")


def drill_tab(res: dict) -> None:
    if pipeline.g(pipeline.g(res.get("state"), "checkpoint"), "locked", default=True):
        lock_guard("drill", res, "The post-checkpoint Gap Drill")
        return
    drill = pipeline.drill_for(res["state"])
    if drill.get("blocked"):
        lock_guard("drill", res, "The post-checkpoint Gap Drill")
        return
    questions = drill.get("questions") or []
    if not questions:
        st.info(drill.get("error") or "The core returned no drill questions for this run.")
        return
    st.caption(
        "Level 1 = facts on the page, Level 2 = trade-offs, Level 3 = the question a skeptical "
        "funder asks to test whether you are serious."
    )
    for index, question in enumerate(questions, start=1):
        text = pipeline.g(question, "text", "question", default=str(question))
        level = str(pipeline.g(question, "level", "level_tag", default="") or "").strip()
        quote_id = str(pipeline.g(question, "quote_id", default="") or "").strip()
        lvl_upper = level.upper()
        lvl_tone = "bad" if "3" in lvl_upper else ("warn" if "2" in lvl_upper else "info")
        badges = ""
        if level:
            badges += chip(lvl_upper, lvl_tone)
        if quote_id:
            badges += chip(quote_id, "neutral")
        st.markdown(
            f'<div class="af-drill-card"><div>{badges}</div>'
            f'<div class="af-drill-q"><strong>{index}.</strong> {text}</div></div>',
            unsafe_allow_html=True,
        )


def export_tab(res: dict) -> None:
    if pipeline.g(pipeline.g(res.get("state"), "checkpoint"), "locked", default=True):
        lock_guard("export", res, "The Audit Export")
        return
    state = res["state"]
    markdown = pipeline.render_audit_markdown(state)
    run_id = pipeline.g(state, "run_id", default="run")
    col1, col2 = st.columns(2)
    col1.download_button(
        "Download audit_report.md", markdown, file_name=f"audit_report_{run_id}.md",
        mime="text/markdown", use_container_width=True,
    )
    try:
        payload = state.to_json() if hasattr(state, "to_json") else json.dumps(state)
        if not isinstance(payload, str):
            payload = json.dumps(payload, indent=2)
        col2.download_button(
            "Download state.json", payload, file_name="state.json",
            mime="application/json", use_container_width=True,
        )
    except Exception as exc:
        col2.caption(f"state.json unavailable: {type(exc).__name__}")
    with st.expander("Preview audit_report.md", expanded=False):
        st.code(markdown[:8000], language="markdown")
    if st.button("Also write ./runs/<run_id>/audit_report.md", use_container_width=True):
        try:
            path = pipeline.export_audit(state, Path("runs") / str(run_id) / "audit_report.md")
            st.success(f"Written to {path}")
        except Exception as exc:
            st.error(f"{type(exc).__name__}: {exc}")


# --------------------------------------------------------------------------- #
# main
# --------------------------------------------------------------------------- #
def _execute_run(profile_dict: dict, record: dict, force_fallback: bool) -> dict:
    profile = pipeline.construct(pipeline.core("FounderProfile"), dict(profile_dict))
    profile = pipeline.profile_for_fixture(profile, record)
    res = pipeline.run_programme(profile, record, force_fallback=bool(force_fallback))
    st.session_state["af_result"] = res
    st.session_state["af_state"] = res["state"]
    st.session_state["af_note"] = f"run {res['run_id']} scored"
    return res


def main() -> None:
    st.set_page_config(
        page_title="Anxiety Fighter — Deterministic Grant & Eligibility Auditor",
        page_icon="AF",
        layout="wide",
        initial_sidebar_state="expanded",
    )
    st.markdown(CSS, unsafe_allow_html=True)

    if pipeline is None:
        render_core_missing({"missing": [f"demo_replay.py ({PIPELINE_ERROR})"], "required": {}})
        return
    report = pipeline.core_report()
    if not report["ok"]:
        render_core_missing(report)
        return

    fixtures = pipeline.load_fixtures()
    if not fixtures:
        st.sidebar.warning(
            "No fixtures found in data/sample_programmes/. Drop the 4 CC0 JSON fixtures there, "
            "or paste a rulebook in the sidebar."
        )
    profile_dict = sidebar_profile()
    record, force_fallback = sidebar_controls(fixtures)
    sidebar_state_io()

    st.sidebar.markdown("### Run")
    if st.sidebar.button("Run pipeline", type="primary", use_container_width=True):
        if record is None:
            st.sidebar.error("Nothing to ingest: pick a fixture or paste a rulebook with text.")
        else:
            try:
                with st.spinner("Ingest -> extract -> verify -> score"):
                    _execute_run(profile_dict, record, force_fallback)
            except pipeline.CoreUnavailable as exc:
                st.sidebar.error(f"agent_core is incomplete: {exc}")
            except pipeline.CoreContractError as exc:
                st.sidebar.error(f"agent_core contract mismatch: {exc}")
            except Exception as exc:
                st.sidebar.error(f"{type(exc).__name__}: {exc}")

    # Auto-load flagship HETIC fixture on initial visit so judges never see a blank screen
    if not st.session_state.get("af_result") and fixtures:
        flagship = next((f for f in fixtures if f.get("programme_id") == "hetic-2026"), fixtures[0])
        try:
            _execute_run(profile_dict, flagship, force_fallback)
        except Exception:
            pass

    active_res = st.session_state.get("af_result")
    meta_html = ""
    if active_res:
        prog_name = str(
            (active_res.get("record") or {}).get("name")
            or (active_res.get("scores") or {}).get("programme_id")
            or "Active run"
        )
        badge_html, _ = tier_badge(active_res)
        meta_html = (
            '<div class="af-masthead-meta">'
            f'<div class="af-masthead-prog">{prog_name}</div>'
            f'<div>{badge_html}</div>'
            "</div>"
        )
    st.markdown(
        '<div class="af-masthead">'
        '<div class="af-masthead-main">'
        '<div class="af-masthead-title">Anxiety Fighter</div>'
        '<div class="af-masthead-sub">Deterministic Grant & Eligibility Audit Ledger — '
        'every rule anchored to its <code>[R-xx]</code> sentence; risky calls wait on a named human checkpoint.</div>'
        "</div>"
        f"{meta_html}"
        "</div>",
        unsafe_allow_html=True,
    )

    if fixtures:
        quick_labels = {
            "hetic-2026": "HETIC 2026 (PASS)",
            "eu-deeptech-seed": "EU DeepTech (FAIL)",
            "mena-youth-climate": "MENA Climate (CONDITIONAL)",
            "global-student-hackathon-stale": "Stale Hackathon (EXPIRED)",
        }
        active_pid = str(((st.session_state.get("af_result") or {}).get("scores") or {}).get("programme_id", ""))
        qcols = st.columns(len(fixtures))
        for col, fix in zip(qcols, fixtures):
            pid = str(fix.get("programme_id", ""))
            label = quick_labels.get(pid, str(fix.get("name", pid))[:26])
            btn_type = "primary" if pid == active_pid else "secondary"
            if col.button(label, key=f"quick_{pid}", type=btn_type, use_container_width=True):
                try:
                    _execute_run(profile_dict, fix, force_fallback)
                    st.rerun()
                except Exception as exc:
                    st.error(f"{type(exc).__name__}: {exc}")

    res = st.session_state.get("af_result")
    if not res:
        st.info(
            "Pick a programme in the sidebar and press **Run pipeline**. The panel then shows the "
            "deadline conversions, the five scorecard cards, the citation audit, and the human "
            "checkpoint that gates the Action Plan, Gap Drill and Export."
        )
        return

    if st.session_state.get("af_note"):
        st.caption(st.session_state["af_note"])

    pipeline_stepper(res)
    status_strip(res)
    scorecard(res)

    with st.expander(
        f"Citation audit - verified vs dropped (THRESHOLD = {pipeline.threshold():.2f})",
        expanded=True,
    ):
        citation_audit(res)

    st.divider()
    st.subheader("Human checkpoint")
    locked = checkpoint_panel(res)

    st.divider()
    prefix = "LOCKED - " if locked else ""
    tabs = st.tabs(
        [
            f"{prefix}Action Plan & Scenario Forecast",
            f"{prefix}Gap-Training Drill (Level 1-3)",
            f"{prefix}Export: audit_report.md + state.json",
        ]
    )
    with tabs[0]:
        action_plan_tab(res)
    with tabs[1]:
        drill_tab(res)
    with tabs[2]:
        export_tab(res)

    warnings = res.get("warnings") or []
    if warnings:
        with st.expander("Diagnostics & core notes", expanded=False):
            for warning in warnings:
                st.caption(f"core note: {warning}")


if __name__ == "__main__":
    main()
