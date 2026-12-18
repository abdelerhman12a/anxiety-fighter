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

# The founder path is a separate layer over the same core. It is imported on its own
# so a missing module turns this section off with a readable message instead of
# breaking the audit panel that already works.
FOUNDER_PATH = None
ECONOMICS = None
COSTS = None
SCENARIOS = None
BRIEF = None
BUDGET = None
BUSINESS = None
FOLLOWUP = None
FOUNDER_PATH_ERROR: str | None = None
#: True when the layer is only unavailable because this process is older than the files
#: on disk (a Streamlit rerun reloads this script but keeps imported modules in memory).
#: That is a stale process, not a defect: the layer is hidden quietly and comes back on
#: the next restart, with nothing on the page for a visitor to see.
FOUNDER_PATH_STALE = False
try:
    from agent_core import founder_path as FOUNDER_PATH
    from agent_core import economics as ECONOMICS
    from agent_core import costs as COSTS
    from agent_core import scenarios as SCENARIOS
    from agent_core import brief as BRIEF
    from agent_core import budget as BUDGET
    from agent_core import business_model as BUSINESS
    from agent_core import followup as FOLLOWUP
except AttributeError as exc:
    # A core symbol the new modules expect is missing from the in-memory core: the
    # process started before these files existed. Hide the layer, say nothing, and
    # leave every founder-path symbol unbound so nothing half-loaded is used.
    FOUNDER_PATH = ECONOMICS = COSTS = SCENARIOS = None
    BRIEF = BUDGET = BUSINESS = FOLLOWUP = None
    FOUNDER_PATH_STALE = True
    FOUNDER_PATH_ERROR = f"{type(exc).__name__}: {exc}"
except Exception as exc:  # pragma: no cover - only if the layer is incomplete
    FOUNDER_PATH_ERROR = f"{type(exc).__name__}: {exc}"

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
.af-num.num-ok {color:#4ade80;} .af-num.num-warn {color:#fbbf24;}
.af-num.num-bad {color:#f87171;} .af-num.num-neutral {color:#e2e8f0;}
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
.chip-info {background:#161e2e; border-color:#334155; color:#cbd5e1;}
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
/* Founder path: five stages, same cells as the audit rail */
.af-rail.fp {grid-template-columns:repeat(7, minmax(96px, 1fr));}
.af-ns {
  /* absent from the rulebook or the record: red, the same as any other missing row */
  font-size:11.5px; color:#fca5a5; font-style:italic;
  background:#2a0f14; border:1px dashed #7f1d1d; border-radius:4px; padding:5px 8px; margin-top:6px;
}
/* ------------------------------------------------------------------ */
/* First screen: one verdict. The state colour is the only strong     */
/* colour on the page; everything else is neutral ink on the ground.  */
/* ------------------------------------------------------------------ */
.af-toprule {
  position:fixed; top:0; left:0; right:0; height:2px; z-index:1000000;
  background:#334155;
}
.af-head {
  display:flex; justify-content:space-between; align-items:baseline; gap:16px;
  font-family:ui-monospace, SFMono-Regular, Menlo, monospace;
  font-size:10.5px; letter-spacing:.22em; text-transform:uppercase; color:#64748b;
  padding:2px 0 0 0;
}
.af-hero {position:relative; padding:126px 0 6px 0;}
.af-hero-wash {
  position:absolute; left:-150px; top:-40px; width:900px; height:520px; pointer-events:none;
  background:radial-gradient(closest-side, var(--af-wash, transparent), transparent 74%);
}
.af-hero-in {position:relative;}
.af-hero-prog {
  display:flex; align-items:center; gap:9px;
  font-family:ui-monospace, SFMono-Regular, Menlo, monospace;
  font-size:11px; letter-spacing:.2em; text-transform:uppercase; color:var(--af-accent);
}
.af-hero-dot {width:5px; height:5px; border-radius:50%; background:var(--af-accent); flex:0 0 auto;}
.af-hero-word {
  font-family:-apple-system, "Segoe UI", "Helvetica Neue", Helvetica, Arial, sans-serif;
  font-size:clamp(54px, 7.4vw, 106px); font-weight:800; letter-spacing:-0.035em;
  line-height:.94; color:var(--af-accent); margin:46px 0 0 -3px;
}
.af-hero-why {font-size:17px; line-height:1.5; color:#cbd5e1; margin-top:26px; max-width:780px;}
.af-hero-when {
  display:flex; align-items:center; gap:14px; flex-wrap:wrap; margin-top:15px;
  font-size:13px; color:#94a3b8; font-variant-numeric:tabular-nums;
}
.af-hero-when i {display:block; width:1px; height:13px; background:#334155;}
.af-pagefoot {
  font-family:ui-monospace, SFMono-Regular, Menlo, monospace;
  font-size:10.5px; letter-spacing:.1em; color:#3b4a5f; margin-top:54px;
}
/* the single control that reveals the audit trail */
.st-key-audit_trail {min-height:calc(100vh - 560px);}
.st-key-audit_trail [data-testid="stExpander"] {border:none !important; background:transparent !important;}
.st-key-audit_trail [data-testid="stExpander"] details {border:none !important; background:transparent !important;}
.st-key-audit_trail [data-testid="stExpander"] summary {
  width:fit-content; background:#111827; border:1px solid #2b3648; border-radius:8px;
  padding:7px 12px 7px 14px; min-height:0; margin-top:22px;
}
.st-key-audit_trail [data-testid="stExpander"] summary:hover {border-color:#3b4a5f;}
.st-key-audit_trail [data-testid="stExpander"] summary > span {
  display:flex; align-items:center; flex-direction:row-reverse; justify-content:flex-end; gap:10px;
}
.st-key-audit_trail [data-testid="stExpander"] summary p {
  margin:0; font-size:11.5px; color:#64748b; letter-spacing:.02em;
  font-family:ui-monospace, SFMono-Regular, Menlo, monospace;
}
.st-key-audit_trail [data-testid="stExpander"] summary p strong {
  color:#e2e8f0; font-size:13.5px; font-weight:650; letter-spacing:0;
  font-family:-apple-system, "Segoe UI", Roboto, "Helvetica Neue", Arial, sans-serif;
}
.st-key-audit_trail [data-testid="stExpander"] summary [data-testid="stIconMaterial"] {
  color:#64748b; font-size:18px;
}
.st-key-audit_trail [data-testid="stExpanderDetails"] {padding:0;}
/* section headers inside the trail */
.af-sec {
  display:flex; justify-content:space-between; align-items:baseline; gap:16px;
  border-top:1px solid #1f2937; margin:34px 0 14px 0; padding-top:15px;
}
.af-sec-l {
  font-family:ui-monospace, SFMono-Regular, Menlo, monospace;
  font-size:10.5px; letter-spacing:.22em; text-transform:uppercase; color:#94a3b8;
}
.af-sec-r {
  font-family:ui-monospace, SFMono-Regular, Menlo, monospace;
  font-size:10.5px; letter-spacing:.06em; color:#64748b; text-align:right;
}
/* the guard proof wraps instead of clipping mid-sentence */
.af-rowno {
  font-family:ui-monospace, SFMono-Regular, Menlo, monospace; font-size:11px; color:#94a3b8;
  margin-right:9px; font-variant-numeric:tabular-nums;
}
.af-ref {
  font-family:ui-monospace, SFMono-Regular, Menlo, monospace; font-size:10.5px; color:#64748b;
}
/* the requirement rows: one list, numbered, each row in its own state colour */
.af-cites {display:grid; grid-template-columns:1fr 1fr; column-gap:36px; margin-top:4px;}
.af-cite {border-top:1px solid #1f2937; padding:11px 0 10px 0;}
.af-cite-top {display:flex; align-items:center; gap:8px; flex-wrap:wrap;}
.af-cite-q {
  font-family:ui-monospace, SFMono-Regular, Menlo, monospace; font-size:11px; color:#94a3b8;
}
.af-cite-ov {
  font-family:ui-monospace, SFMono-Regular, Menlo, monospace; font-size:10.5px;
  color:#64748b; margin-left:auto;
}
.af-cite-text {font-size:12.5px; color:#cbd5e1; line-height:1.45; margin-top:5px;}
.af-cite-sub {font-size:11px; color:#94a3b8; margin-top:3px;}
.af-result {margin:0; padding-top:0; border-top:none;}
.af-result-lab {
  font-family:ui-monospace, SFMono-Regular, Menlo, monospace;
  font-size:10.5px; letter-spacing:.22em; text-transform:uppercase; color:#94a3b8;
}
.af-result-row {
  display:grid; grid-template-columns:repeat(3, minmax(120px, 1fr)); gap:1px;
  margin-top:14px; background:#1f2937; border:1px solid #1f2937; border-radius:8px; overflow:hidden;
}
.af-result-cell {background:#111827; padding:16px 18px;}
.af-result-n {
  font-size:42px; font-weight:750; line-height:1.05; letter-spacing:-0.02em;
  font-variant-numeric:tabular-nums;
}
.af-result-cell.bad .af-result-n {color:#f87171;}
.af-result-cell.warn .af-result-n {color:#fbbf24;}
.af-result-cell.ok .af-result-n {color:#4ade80;}
.af-result-k {
  font-family:ui-monospace, SFMono-Regular, Menlo, monospace;
  font-size:10.5px; letter-spacing:.16em; text-transform:uppercase; color:#94a3b8; margin-top:6px;
}
.af-guard {
  font-family:ui-monospace, SFMono-Regular, Menlo, monospace; font-size:11.5px; color:#cbd5e1;
  background:#0d1320; border:1px solid #1f2937; border-left:2px solid #ef4444; border-radius:4px;
  padding:8px 10px; margin:6px 0 4px 0; white-space:pre-wrap; word-break:break-word; line-height:1.5;
}
/* the uploader's size hint is a Streamlit default, not part of the ledger */
.stFileUploader small {display:none;}
/* app chrome: the mockup's first screen has no Deploy button and no page-top padding */
[data-testid="stToolbarActions"], .stToolbarActions {display:none;}
[data-testid="stAppDeployButton"], [data-testid="stMainMenu"] {display:none;}
[data-testid="stHeader"] {background:transparent;}
[data-testid="stMainBlockContainer"] {padding-top:2.6rem; padding-bottom:3rem;}

/* ------------------------------------------------------------------ */
/* Main sections: a liquid-glass card, one level above the sub-groups  */
/* inside it. Sub-groups stay plain so the hierarchy reads at once.    */
/* ------------------------------------------------------------------ */
[data-testid="stMainBlockContainer"] {
  background-image:
    radial-gradient(620px 420px at 6% -2%, rgba(59,130,246,0.16), transparent 66%),
    radial-gradient(680px 460px at 100% 8%, rgba(34,197,94,0.10), transparent 70%),
    radial-gradient(560px 420px at 44% 100%, rgba(99,102,241,0.12), transparent 70%);
  background-repeat: no-repeat;
  background-attachment: fixed;
}
.af-block-head {
  display:flex; align-items:baseline; gap:12px; flex-wrap:wrap;
  padding:0 0 11px 0; margin:0 0 13px 0; border-bottom:1px solid rgba(255,255,255,0.075);
}
.af-block-no {
  font-family:ui-monospace, SFMono-Regular, Menlo, monospace;
  font-size:10.5px; letter-spacing:.18em; color:#64748b;
}
.af-block-t {
  font-size:12.5px; font-weight:750; letter-spacing:.16em; text-transform:uppercase; color:#e8eef7;
}
.af-block-m {
  margin-left:auto; font-family:ui-monospace, SFMono-Regular, Menlo, monospace;
  font-size:10.5px; letter-spacing:.04em; color:#7b8aa0; text-align:right;
}
.st-key-blk_evidence, .st-key-blk_scorecard, .st-key-blk_requirements,
.st-key-blk_checkpoint, .st-key-blk_result, .st-key-blk_founder,
.st-key-blk_followup, .st-key-blk_outputs {
  position:relative;
  border-radius:16px; padding:15px 18px 17px 18px; margin:0 0 14px 0;
  background-image:
    radial-gradient(120% 78% at 10% -22%, rgba(150,200,255,0.10), transparent 62%),
    linear-gradient(152deg, rgba(255,255,255,0.075) 0%, rgba(255,255,255,0.028) 46%, rgba(255,255,255,0.010) 100%);
  background-color: rgba(12,18,30,0.52);
  border:1px solid rgba(255,255,255,0.09);
  box-shadow:
    inset 0 1px 0 rgba(255,255,255,0.11),
    inset 0 -1px 0 rgba(255,255,255,0.035),
    0 20px 44px rgba(0,0,0,0.40);
  backdrop-filter: blur(18px) saturate(132%);
  -webkit-backdrop-filter: blur(18px) saturate(132%);
}
/* ---------------------------------------------------------------- */
/* Phone: one comfortable column. Nothing squeezed side by side.     */
/* ---------------------------------------------------------------- */
@media (max-width: 640px) {
  [data-testid="stMainBlockContainer"] {
    padding-left:0.8rem !important; padding-right:0.8rem !important; padding-top:1.1rem !important;
  }
  .af-head {font-size:9px; letter-spacing:.15em;}
  .af-hero {padding:30px 0 2px 0;}
  .af-hero-wash {width:430px; height:300px; left:-96px; top:-24px;}
  .af-hero-prog {font-size:9.5px; letter-spacing:.13em; gap:7px;}
  .af-hero-word {font-size:clamp(40px, 13.5vw, 62px); margin-top:22px; line-height:.98;}
  .af-hero-why {font-size:15px; margin-top:14px; line-height:1.5;}
  .af-hero-when {font-size:12px; gap:8px; margin-top:11px;}
  .af-pagefoot {margin-top:24px; font-size:9.5px; letter-spacing:.05em; word-break:break-word;}
  /* the one control: full width, so the tap target is the whole row */
  .st-key-audit_trail {min-height:0;}
  .st-key-audit_trail [data-testid="stExpander"] summary {width:100%; padding:9px 12px;}
  .st-key-audit_trail [data-testid="stExpander"] summary p {font-size:10.5px; line-height:1.4;}
  .st-key-audit_trail [data-testid="stExpander"] summary p strong {font-size:13px;}
  /* every side-by-side block becomes a single column: cards, rails, pairs */
  [data-testid="stHorizontalBlock"] {flex-wrap:wrap !important; gap:10px !important;}
  [data-testid="column"] {flex:1 1 100% !important; width:100% !important; min-width:0 !important;}
  /* the glass cards: same look, less blur and padding so the phone stays quick */
  .st-key-blk_evidence, .st-key-blk_scorecard, .st-key-blk_requirements,
  .st-key-blk_checkpoint, .st-key-blk_result, .st-key-blk_founder,
  .st-key-blk_followup, .st-key-blk_outputs {
    border-radius:14px; padding:13px 13px 15px 13px; margin-bottom:12px;
    background-color: rgba(12,18,30,0.62);
    backdrop-filter: blur(12px) saturate(125%);
    -webkit-backdrop-filter: blur(12px) saturate(125%);
  }
  .af-block-head {gap:8px; padding-bottom:9px; margin-bottom:11px;}
  .af-block-no {font-size:10px;}
  .af-block-t {font-size:11.5px; letter-spacing:.13em;}
  .af-block-m {margin-left:0; width:100%; text-align:left; font-size:10px; line-height:1.4;}
  .af-card {min-height:0; padding:12px 13px;}
  .af-num {font-size:25px;}
  .af-rail, .af-rail.fp {grid-template-columns:1fr 1fr;}
  .af-step {border-right:none; border-bottom:1px solid #1f2937; padding:9px 10px;}
  .af-meta-bar .af-cell {flex:1 1 100%; border-right:none; border-bottom:1px solid #1f2937;}
  .af-meta-bar .af-cell:last-child {border-bottom:none;}
  .af-cites {
    grid-template-columns:1fr !important; grid-auto-flow:row !important;
    grid-template-rows:none !important; column-gap:0;
  }
  .af-cite-text {font-size:13px; line-height:1.5;}
  .af-result-row {grid-template-columns:1fr;}
  .af-result-cell {display:flex; align-items:baseline; gap:14px; padding:12px 14px;}
  .af-result-n {font-size:30px;}
  .af-result-k {margin-top:0; font-size:10px;}
  .af-sec {margin:20px 0 10px 0; gap:6px; flex-wrap:wrap;}
  /* tabs wrap into rows instead of clipping the last one */
  [role="tablist"] {flex-wrap:wrap !important; overflow:visible !important; gap:5px 6px !important;}
  [role="tablist"] button {
    padding:5px 9px !important; font-size:12px !important; height:auto !important;
    border-radius:5px 5px 0 0 !important;
  }
  [role="tablist"] button[aria-selected="true"] {
    border-bottom:2px solid #3b82f6; background:rgba(59,130,246,0.10);
  }
  .af-sec-r {text-align:left;}
  .af-lock {padding:14px 15px;}
  .af-lock h3 {font-size:14.5px;}
  .af-quote {font-size:11px;}
  .af-guard {font-size:10.5px;}
}
/* ---------------------------------------------------------------- */
/* The one control: sun and moon side by side, the live one filled.   */
/* ---------------------------------------------------------------- */
.stApp, [data-testid="stAppViewContainer"] {background-color:var(--af-bg) !important;}
/* the header band sits on top of the page and would swallow the tap; the
   controls inside it (sidebar handle) keep their own pointer events */
[data-testid="stHeader"], [data-testid="stToolbar"] {pointer-events:none !important;}
[data-testid="stHeader"] button, [data-testid="stHeader"] a,
[data-testid="stSidebarCollapsedControl"], [data-testid="stSidebarCollapsedControl"] * {
  pointer-events:auto !important;
}
.st-key-af_theme {display:flex; justify-content:flex-end; margin:0 0 2px 0; width:100% !important;}
.st-key-af_theme [data-testid="stButtonGroup"] {
  width:auto !important; gap:2px; padding:3px;
  background:var(--af-seg-bg); border:1px solid var(--af-seg-border); border-radius:999px;
}
.st-key-af_theme button {
  min-height:32px !important; padding:0 12px !important;
  border:none !important; border-radius:999px !important; background:transparent !important;
  box-shadow:none !important; color:var(--af-seg-ink) !important;
}
.st-key-af_theme button p {font-size:17px !important; line-height:1 !important; margin:0 !important; font-family:"Apple Color Emoji","Segoe UI Emoji","Noto Color Emoji",system-ui,sans-serif !important;}
.st-key-af_theme button[aria-pressed="true"], .st-key-af_theme button[aria-checked="true"],
.st-key-af_theme button[kind*="Active"], .st-key-af_theme button[data-testid*="Active"] {
  background:var(--af-seg-active) !important;
}
@media (max-width: 640px) {
  .st-key-af_theme {margin:-2px 0 0 0;}
  .st-key-af_theme button {min-height:36px !important; padding:0 15px !important;}
  .st-key-af_theme button p {font-size:19px !important;}
}
</style>
"""

_THEME_TOKENS_LIGHT = {
 # page / surfaces
 "#0b0f19": "#fbfcfd", "#111827": "#f4f6f8", "#0d1320": "#eef2f6", "#161e2e": "#eef2f6",
 "#1f2937": "#e3e8ee", "#334155": "#cbd5e1", "#2b3648": "#cbd5e1", "#3b4a5f": "#64748b",
 # ink
 "#f1f5f9": "#0f172a", "#f8fafc": "#0b1220", "#e8eef7": "#0f172a", "#e2e8f0": "#1e293b",
 "#cbd5e1": "#334155", "#94a3b8": "#64748b", "#64748b": "#64748b", "#7b8aa0": "#64748b",
 # accent
 "#3b82f6": "#0f766e",
 # status: same families, role-swapped for a light surface
 "#4ade80": "#166534", "#86efac": "#14532d", "#14532d": "#86efac", "#dcfce7": "#14532d",
 "#166534": "#166534", "#071b11": "#dcfce7", "#072415": "#dcfce7", "#22c55e": "#22c55e",
 "#fbbf24": "#a16207", "#fcd34d": "#78350f", "#78350f": "#fcd34d", "#291c07": "#fef3c7",
 "#231806": "#fef3c7", "#fef3c7": "#78350f", "#92400e": "#92400e", "#f59e0b": "#f59e0b",
 "#f87171": "#991b1b", "#fca5a5": "#7f1d1d", "#7f1d1d": "#fca5a5", "#2a0f14": "#fee2e2",
 "#1a0c10": "#fee2e2", "#220b10": "#fee2e2", "#fee2e2": "#7f1d1d", "#991b1b": "#991b1b",
 "#ef4444": "#ef4444",
 # glass, hairlines, shadows, washes
 "rgba(12,18,30,0.52)": "rgba(255,255,255,0.92)",
 "rgba(12,18,30,0.62)": "rgba(255,255,255,0.94)",
 "rgba(255,255,255,0.075)": "rgba(15,23,42,0.08)",
 "rgba(255,255,255,0.09)": "rgba(15,23,42,0.10)",
 "rgba(255,255,255,0.11)": "rgba(255,255,255,0.95)",
 "rgba(255,255,255,0.035)": "rgba(15,23,42,0.03)",
 "rgba(255,255,255,0.028)": "rgba(15,23,42,0.012)",
 "rgba(255,255,255,0.010)": "rgba(15,23,42,0.004)",
 "rgba(0,0,0,0.36)": "rgba(15,23,42,0.10)",
 "rgba(0,0,0,0.40)": "rgba(15,23,42,0.10)",
 "rgba(59,130,246,0.16)": "rgba(15,118,110,0.10)",
 "rgba(59,130,246,0.10)": "rgba(15,118,110,0.10)",
 "rgba(99,102,241,0.12)": "rgba(100,116,139,0.12)",
 "rgba(34,197,94,0.10)": "rgba(15,118,110,0.06)",
 "rgba(150,200,255,0.10)": "rgba(255,255,255,0.85)",
 "rgba(74,222,128,0.10)": "rgba(34,197,94,0.14)",
 "rgba(74,222,128,0.45)": "rgba(34,197,94,0.55)",
 "rgba(251,191,36,0.10)": "rgba(245,158,11,0.16)",
 "rgba(251,191,36,0.55)": "rgba(245,158,11,0.65)",
 "rgba(248,113,113,0.10)": "rgba(239,68,68,0.12)",
 "rgba(248,113,113,0.55)": "rgba(239,68,68,0.65)",
}

#: added on white only: the status tiles keep a trace of their own colour
_CARD_TINT_MARKER = ".neutral {border-top-color:#cbd5e1;} .neutral .af-num {color:#1e293b;}"
_CARD_TINT = "\n.af-card.ok {background:#f7fdf9;} .af-card.warn {background:#fffdf4;} .af-card.bad {background:#fff8f8;}"

#: Streamlit's own theme variables plus the status inks, per theme
_THEME_VARS = {
 "light": (
  "--background-color:#fbfcfd;--secondary-background-color:#f4f6f8;"
  "--text-color:#0f172a;--primary-color:#0f766e;"
  "--af-bg:#fbfcfd;--af-seg-bg:rgba(255,255,255,0.92);--af-seg-border:#cbd5e1;"
  "--af-seg-active:#eef2f6;--af-seg-ink:#0f172a;"
  "--af-ok-ink:#166534;--af-ok-wash:rgba(34,197,94,0.14);--af-ok-rule:rgba(34,197,94,0.55);"
  "--af-warn-ink:#a16207;--af-warn-wash:rgba(245,158,11,0.16);--af-warn-rule:rgba(245,158,11,0.65);"
  "--af-bad-ink:#991b1b;--af-bad-wash:rgba(239,68,68,0.12);--af-bad-rule:rgba(239,68,68,0.65);"
 ),
 "dark": (
  "--background-color:#0b0f19;--secondary-background-color:#111827;"
  "--text-color:#f1f5f9;--primary-color:#3b82f6;"
  "--af-bg:#0b0f19;--af-seg-bg:rgba(255,255,255,0.06);--af-seg-border:rgba(255,255,255,0.14);"
  "--af-seg-active:rgba(255,255,255,0.16);--af-seg-ink:#f1f5f9;"
  "--af-ok-ink:#4ade80;--af-ok-wash:rgba(74,222,128,0.10);--af-ok-rule:rgba(74,222,128,0.45);"
  "--af-warn-ink:#fbbf24;--af-warn-wash:rgba(251,191,36,0.10);--af-warn-rule:rgba(251,191,36,0.55);"
  "--af-bad-ink:#f87171;--af-bad-wash:rgba(248,113,113,0.10);--af-bad-rule:rgba(248,113,113,0.55);"
 ),
}

THEME_KEY = "af_theme"
THEME_DEFAULT = "light"
THEME_ICON = {"light": "\u2600\ufe0f", "dark": "\U0001f319"}


def _swap_tokens(text: str, mapping: dict[str, str]) -> str:
    """Rewrite whole colour tokens only. Every match is parked on a placeholder
    first, so a value written by one rule is never picked up by the next."""
    items = sorted(mapping.items(), key=lambda kv: -len(kv[0]))
    held: dict[str, str] = {}
    for i, (key, value) in enumerate(items):
        token = f"\x00{i}\x00"
        held[token] = value
        if key.startswith("rgba"):
            pattern = re.escape(key).replace(r"\ ", r"\s*").replace(",", r"\s*,\s*")
        else:
            pattern = re.escape(key) + r"(?![0-9a-fA-F])"
        text = re.sub(pattern, token, text, flags=re.I)
    for token, value in held.items():
        text = text.replace(token, value)
    return text


def theme_css(theme: str) -> str:
    """The whole sheet for one theme: Palette C on white, the original navy on dark.
    Both carry the same structure, the same type and the same status colours."""
    if theme == "dark":
        css = CSS
    else:
        css = _swap_tokens(CSS, _THEME_TOKENS_LIGHT)
        css = css.replace(_CARD_TINT_MARKER, _CARD_TINT_MARKER + _CARD_TINT, 1)
    return css.replace("<style>", "<style>:root,.stApp{" + _THEME_VARS[theme] + "}", 1)


def current_theme() -> str:
    st.session_state.setdefault(THEME_KEY, THEME_DEFAULT)
    return str(st.session_state[THEME_KEY])


def theme_switch() -> None:
    """Sun and moon, both on screen: the sun is the white ledger, the moon the dark one."""
    def label(value: str) -> str:
        return THEME_ICON.get(value, value)

    control = getattr(st, "segmented_control", None)
    if control is not None:
        control("Ledger theme", list(THEME_ICON), format_func=label,
                key=THEME_KEY, label_visibility="collapsed")
    else:  # older Streamlit: same choice, same place
        st.radio("Ledger theme", list(THEME_ICON), format_func=label,
                 key=THEME_KEY, horizontal=True, label_visibility="collapsed")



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
        "bad" if gate == "NOT_ASSESSED" else "warn" if gate == "CONDITIONAL" else "done")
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
            "NOT_ASSESSED": "bad"}.get(str(gate).upper(), "neutral")


def card(label: str, value: str, sub: str = "", tone: str = "neutral",
         num_tone: str = "") -> str:
    """A scorecard tile. `tone` is the 2px top rule, `num_tone` the numeral's own colour."""
    num_cls = f" num-{num_tone}" if num_tone else ""
    return (
        f'<div class="af-card {tone}"><div class="af-lab">{label}</div>'
        f'<div class="af-num{num_cls}">{value}</div><div class="af-sub">{sub}</div></div>'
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


VERDICT_WORDS: dict[str, tuple[str, str, str, str, str]] = {
    # gate -> (one word, tone, accent ink, radial wash, top rule)
    # the colours are CSS variables, so the sun/moon switch repaints them with the page
    "PASS": ("ELIGIBLE", "ok", "var(--af-ok-ink)",
             "var(--af-ok-wash)", "var(--af-ok-rule)"),
    "CONDITIONAL": ("CONDITIONAL", "warn", "var(--af-warn-ink)",
                    "var(--af-warn-wash)", "var(--af-warn-rule)"),
    "FAIL": ("NOT ELIGIBLE", "bad", "var(--af-bad-ink)",
             "var(--af-bad-wash)", "var(--af-bad-rule)"),
    "NOT_ASSESSED": ("NOT ASSESSED", "bad", "var(--af-bad-ink)",
                     "var(--af-bad-wash)", "var(--af-bad-rule)"),
}


def verdict_for(gate: str) -> tuple[str, str, str, str, str]:
    """The gate's one word, and the only strong colour the first screen uses."""
    return VERDICT_WORDS.get(str(gate or "").upper(), VERDICT_WORDS["NOT_ASSESSED"])


def _plural(count: int, one: str, many: str = "") -> str:
    return one if count == 1 else (many or one + "s")


def verdict_reason(res: dict, gate: str, pending_n: int) -> str:
    """One line of why, built only from the numbers the core already reports."""
    scores = res.get("scores") or {}
    hard = len(scores.get("failing_hard_rules") or [])
    gate = str(gate or "").upper()
    if gate == "PASS":
        head = "Every hard rule is verified"
    elif gate == "CONDITIONAL":
        head = f"{hard} {_plural(hard, 'hard rule')} could not be assessed"
    elif gate == "FAIL":
        head = f"{hard} {_plural(hard, 'hard rule')} {'is' if hard == 1 else 'are'} not met"
    else:
        reason = str(scores.get("gate_reason") or "").strip().rstrip(".")
        head = (reason[:1].upper() + reason[1:]) if reason else "No eligibility rule could be assessed"
    if pending_n:
        tail = (f"{pending_n} {_plural(pending_n, 'row')} "
                f"still {'needs' if pending_n == 1 else 'need'} your call")
    else:
        tail = "no row is waiting on you"
    return f"{head}, and {tail}."


def deadline_line(res: dict) -> tuple[str, str]:
    """(when, how long left) as one quiet row. Never guesses a missing deadline."""
    deadline = res.get("deadline") or {}
    if str(deadline.get("status", "OK")).upper() != "OK":
        return (f"deadline {str(deadline.get('status')).lower()} - confirm it against the "
                "official page", "")
    when = str(deadline.get("cairo") or "-")
    when = re.sub(r"^[A-Z][a-z]{2} ", "", when)  # "Sun 28 Feb 2027 17:00 Cairo" -> "28 Feb ..."
    hours = deadline.get("hours_left")
    if hours is None:
        return when, "hours left unknown"
    hours = float(hours)
    if hours < 1:
        return when, "less than an hour left"
    return when, f"{hours:,.0f} hours left"


def _extraction_source(res: dict) -> str:
    return ("extraction recorded" if res.get("extraction_source") == "fixture-recorded"
            else "extraction live")


def audit_meta(res: dict, verified_n: int, dropped_n: int) -> str:
    deadline = res.get("deadline") or {}
    snap = "snapshot stale" if deadline.get("stale") else "snapshot fresh"
    return (f"threshold {pipeline.threshold():.2f} \u00b7 {snap} \u00b7 "
            f"{_extraction_source(res)} \u00b7 {verified_n} kept / {dropped_n} dropped")


def _stamp(value) -> str:
    """A UTC stamp a human reads: no microseconds."""
    text = pipeline.iso(value)
    try:
        return datetime.fromisoformat(text).strftime("%Y-%m-%d %H:%M UTC")
    except Exception:
        return text


def result_counts(kept: list[dict], lost: list[dict]) -> dict[str, int]:
    """How many requirements are missing, need adjusting, or are fine.

    Counted from the rows the page renders, one row per requirement, so the closing
    block always agrees with the list above it.
    """
    counts = {"bad": 0, "warn": 0, "ok": 0}
    for row in list(lost) + list(kept):
        tone = row.get("tone", "warn")
        counts[tone if tone in counts else "warn"] += 1
    return counts


def closing_result(counts: dict[str, int]) -> None:
    """The closing result block: three counts, each in its own state colour."""
    st.markdown(
        '<div class="af-result">'
        '<div class="af-result-row">'
        f'<div class="af-result-cell bad"><div class="af-result-n">{counts.get("bad", 0)}</div>'
        '<div class="af-result-k">missing</div></div>'
        f'<div class="af-result-cell warn"><div class="af-result-n">{counts.get("warn", 0)}</div>'
        '<div class="af-result-k">needs adjusting</div></div>'
        f'<div class="af-result-cell ok"><div class="af-result-n">{counts.get("ok", 0)}</div>'
        '<div class="af-result-k">fine</div></div>'
        "</div></div>",
        unsafe_allow_html=True,
    )


def page_foot(res: dict) -> None:
    """The very quiet line at the bottom of the page."""
    deadline = res.get("deadline") or {}
    snap = "snapshot stale" if deadline.get("stale") else "snapshot fresh"
    text = f"{snap} \u00b7 {_extraction_source(res)} \u00b7 threshold {pipeline.threshold():.2f}"
    st.markdown(f'<div class="af-pagefoot">{html.escape(text)}</div>', unsafe_allow_html=True)


def section_head(left: str, right: str = "") -> None:
    st.markdown(
        f'<div class="af-sec"><div class="af-sec-l">{html.escape(left)}</div>'
        f'<div class="af-sec-r">{html.escape(right)}</div></div>',
        unsafe_allow_html=True,
    )


def block_head(number: str, title: str, meta: str = "") -> None:
    """The title bar of a main section: one level above the sub-groups it holds."""
    meta_html = f'<span class="af-block-m">{html.escape(meta)}</span>' if meta else ""
    st.markdown(
        f'<div class="af-block-head"><span class="af-block-no">{html.escape(number)}</span>'
        f'<span class="af-block-t">{html.escape(title)}</span>{meta_html}</div>',
        unsafe_allow_html=True,
    )


def first_screen(res: dict, verified_n: int, pending_n: int) -> None:
    """The whole first screen: programme, one verdict word, why, when, and the one control."""
    scores = res.get("scores") or {}
    gate = str(scores.get("gate", "")).upper()
    word, _tone, accent, wash, line = verdict_for(gate)
    programme = str(
        (res.get("record") or {}).get("name")
        or scores.get("programme_id")
        or "Active run"
    )
    reason = verdict_reason(res, gate, pending_n)
    when, left = deadline_line(res)
    when_row = f"<span>{html.escape(when)}</span>"
    if left:
        when_row += f"<i></i><span>{html.escape(left)}</span>"
    st.markdown(
        "<style>"
        f".af-hero {{--af-accent:{accent}; --af-wash:{wash};}}"
        f".af-toprule {{background:{line};}}"
        "</style>"
        '<div class="af-toprule"></div>'
        '<div class="af-head"><div>Anxiety Fighter</div><div>Eligibility ledger</div></div>'
        '<div class="af-hero"><div class="af-hero-wash"></div><div class="af-hero-in">'
        f'<div class="af-hero-prog"><span class="af-hero-dot"></span>{html.escape(programme)}</div>'
        f'<div class="af-hero-word">{html.escape(word)}</div>'
        f'<div class="af-hero-why">{html.escape(reason)}</div>'
        f'<div class="af-hero-when">{when_row}</div>'
        "</div></div>",
        unsafe_allow_html=True,
    )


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
    default_index = next(
        (i for i, f in enumerate(fixtures) if f.get("programme_id") == "hetic-2026"), 0
    )
    choice = st.sidebar.selectbox("Rulebook source", labels, index=default_index if labels else None)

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
            '<div class="af-v" style="color:var(--af-warn-ink)">STALE DATA WARNING'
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

    def pct_tone(value) -> str:
        """A percentage speaks for itself: >= 70 is the pass colour, below it the warn colour."""
        if value is None:
            return "neutral"
        if float(value) <= 0.0:
            return "bad"
        return "ok" if float(value) >= 70 else "warn"

    cols = st.columns(5)
    cols[0].markdown(
        card("Eligibility gate", gate, gate_sub, tone_for_gate(gate), tone_for_gate(gate)),
        unsafe_allow_html=True,
    )
    cols[1].markdown(
        card(
            "C_gen",
            f"{float(c_gen):.2f}%" if c_gen is not None else "-",
            "general compliance" + (" / B_gen open" if s.get("b_gen") else ""),
            pct_tone(c_gen),
            pct_tone(c_gen),
        ),
        unsafe_allow_html=True,
    )
    cols[2].markdown(
        card(
            "C_leg",
            f"{float(c_leg):.2f}%" if c_leg is not None else "-",
            ("legal compliance clear" if not b_leg
             else "weight-3 legal rule not verified " + chip("B_LEG BLOCKER", "bad")),
            pct_tone(c_leg),
            pct_tone(c_leg),
        ),
        unsafe_allow_html=True,
    )
    cols[3].markdown(
        card(
            "F_prog",
            f"{float(f_prog):.2f}" if f_prog is not None else "-",
            "out of 100 / gate-weighted (FAIL=0, CONDITIONAL x0.7)",
            "neutral",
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
             "warn" if "AMBIG" in band.upper() else "neutral", "neutral"),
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


EVIDENCE_TONE = {
    "VERIFIED": "ok", "PARTIAL": "warn", "UNCLEAR": "warn", "MISSING": "bad",
}
_TONE_ORDER = {"bad": 0, "warn": 1, "ok": 2, "neutral": 3}


def citation_rows(res: dict) -> tuple[list[dict], list[dict]]:
    """(kept, dropped) requirement rows, each with its own state, worst state first.

    One function feeds both the list on screen and the closing counts, so the two can
    never disagree.
    """
    verified = list(res.get("verified_items") or [])
    if not verified:
        verified = list(res.get("verified_requirements") or []) + list(
            res.get("verified_hard_rules") or []
        )
    dropped = list(res.get("dropped") or [])
    snapshot_obj = res.get("snapshot")
    smap = pipeline.source_map(snapshot_obj) if snapshot_obj is not None else {}

    kept: list[dict] = []
    for wrapper in verified:
        item = pipeline.as_requirement(wrapper) or wrapper
        ratio = _overlap(wrapper, smap)
        evidence = str(
            pipeline.enum_value(pipeline.g(item, "evidence"), "VERIFIED")
        ).upper()
        kept.append(
            {
                "quote": str(pipeline.g(item, "quote_id", default="UNKNOWN")),
                "overlap": f"{ratio:.2f}" if ratio is not None else "pass",
                "evidence": evidence,
                "tone": EVIDENCE_TONE.get(evidence, "warn"),
                "text": str(pipeline.g(item, "text", default="")),
            }
        )
    kept.sort(key=lambda row: _TONE_ORDER.get(row["tone"], 3))

    lost: list[dict] = []
    for wrapper in dropped:
        item = pipeline.as_requirement(wrapper) or wrapper
        lost.append(
            {
                "quote": str(pipeline.g(item, "quote_id", default="UNKNOWN")),
                "reason": str(pipeline.g(wrapper, "reason", default="UNVERIFIED_EXTRACTION")),
                "evidence": "DROPPED",
                "tone": "bad",
                "text": str(pipeline.g(item, "text", default="")),
            }
        )
    return kept, lost


def _cite_html(number: int, row: dict) -> str:
    sub = f'<div class="af-cite-sub">{html.escape(row["reason"])}</div>' if row.get("reason") else ""
    return (
        '<div class="af-cite">'
        '<div class="af-cite-top">'
        f'<span class="af-rowno">{number}</span>'
        f'<span class="af-cite-q">[{html.escape(row["quote"])}]</span>'
        + chip(html.escape(row["evidence"]), row["tone"])
        + f'<span class="af-cite-ov">{html.escape(row.get("overlap", ""))}</span>'
        "</div>"
        f'<div class="af-cite-text">{html.escape(row["text"])}</div>'
        f"{sub}</div>"
    )


def citation_audit(res: dict, kept: list[dict] | None = None,
                   lost: list[dict] | None = None) -> None:
    threshold = pipeline.threshold()
    if kept is None or lost is None:
        kept, lost = citation_rows(res)

    block_head(
        "03",
        "Requirements",
        f"verified {len(kept)} \u00b7 dropped {len(lost)} \u00b7 threshold {threshold:.2f}",
    )
    st.caption(
        f"Every extracted item must point at its own [R-xx] chunk: THRESHOLD = {threshold:.2f} "
        "overlap, or a verbatim substring of 15+ characters inside that exact chunk. Anything "
        "that fails is dropped here and never reaches the scorecard."
    )
    if not kept and not lost:
        st.info("No requirement rows in this run.")
        return
    # red first, then amber, then the passes: what needs attention reads first.
    items = list(lost) + list(kept)
    blocks = [_cite_html(number, row) for number, row in enumerate(items, 1)]
    # two columns, filled down the left one first so the numbers read 1, 2, 3 down the list
    rows_n = max(1, (len(items) + 1) // 2)
    st.markdown(
        f'<div class="af-cites" style="grid-template-rows:repeat({rows_n}, auto);' 
        f'grid-auto-flow:column">{"".join(blocks)}</div>',
        unsafe_allow_html=True,
    )
    if lost:
        st.caption(
            "DROPPED: the quote could not be located in the rulebook, so the item is not scored."
        )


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
        guard = (f"assert_unlocked(checkpoint, '{action}')\n"
                 f"  -> {proof['type']}: {proof['error']}")
        st.markdown(f'<div class="af-guard">{html.escape(guard)}</div>', unsafe_allow_html=True)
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
    _tone_rank = {"BLOCKED": 0, "MISSING": 0, "UNCLEAR": 1}
    rows.sort(key=lambda r: _tone_rank.get(str(r.get("status", "")).upper(), 2))
    decided_overrides = sum(
        1 for r in rows
        if st.session_state.get(widget_key("act", r["row_id"]), "Confirm Blocker") != "Confirm Blocker"
        or len(str(st.session_state.get(widget_key("rat", r["row_id"]), "")).strip()) >= MIN_RATIONALE
    )
    block_head(
        "04",
        "Human checkpoint",
        f"{decided_overrides} of {len(rows)} decided" if rows else "nothing to decide",
    )

    if not locked:
        st.markdown(
            '<div class="af-lock open"><h3>CHECKPOINT SIGNED</h3>'
            f"<p>Signed by <b>{pipeline.g(checkpoint, 'signed_off_by', default='-')}</b> at "
            f"{_stamp(pipeline.g(checkpoint, 'signed_off_at'))}. Action Plan, Gap Drill "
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
                        "rationale": pipeline.g(decision, "rationale", default="") or "-",
                        "decided_at": _stamp(pipeline.g(decision, "decided_at_utc")),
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
        pct = int(100 * decided_overrides / len(rows)) if rows else 100
        st.markdown(
            f"**Pending rows requiring decision:** {len(rows)} "
            f"({decided_overrides}/{len(rows)} ready for sign-off)"
            f'<div class="af-progress"><div class="af-progress-fill" style="width:{pct}%"></div></div>',
            unsafe_allow_html=True,
        )

    smap = pipeline.source_map(res.get("snapshot")) if res.get("snapshot") is not None else {}
    for number, row in enumerate(rows, 1):
        row_id = row["row_id"]
        status = str(row.get("status", "PENDING")).upper()
        tone = {"BLOCKED": "bad", "MISSING": "bad", "UNCLEAR": "warn"}.get(status, "neutral")
        qid = str(row.get("quote_id", "UNKNOWN") or "UNKNOWN")
        src_sentence = smap.get(qid, "")
        with st.container(border=True):
            left, right = st.columns([3, 2])
            with left:
                st.markdown(
                    f'<span class="af-rowno">{number}</span>'
                    + chip(status, tone)
                    + chip(str(row.get("kind", "")).upper() or "ROW", "neutral")
                    + f' <span class="af-ref">{html.escape(str(row_id))} / [{html.escape(qid)}]</span>',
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
                    f"{_stamp(info.get('signed_off_at'))}"
                )
                st.rerun()
            except Exception as exc:
                st.error(f"{type(exc).__name__}: {exc}")
    return True


# --------------------------------------------------------------------------- #
# 0. founder path: match, brief, budget, business model (before the audit)
#
# The founder path is a reading layer over the same core. It ranks programmes,
# re-reads the rulebook, proposes a budget and asks the founder about their own
# business. It states no verdict and writes no file: every write below goes
# through agent_core.checkpoint.assert_unlocked('export'), so the human
# checkpoint still gates everything that leaves the app.
# --------------------------------------------------------------------------- #
FOUNDER_STAGES = (
    ("01", "Match", "which programme first, and why"),
    ("02", "Fund brief", "what it gives, wants, asks later"),
    ("03", "Budget plan", "how the award would be spent"),
    ("04", "Business model", "who pays, for what, at what margin"),
    ("05", "Use cases", "what to paste, and the arithmetic best case"),
    ("06", "Cost & odds", "what applying costs, and three outcomes"),
    ("07", "Follow-up", "what went out, what came back"),
)


def _profile_for(profile_dict: dict, record: dict):
    """The same profile the audit run uses for that programme, overrides included."""
    profile = pipeline.construct(pipeline.core("FounderProfile"), dict(profile_dict))
    return pipeline.profile_for_fixture(profile, record)


def _bundle_key(profile_dict: dict, fixtures: list, force_fallback: bool) -> str:
    import hashlib

    payload = json.dumps(
        [profile_dict, [str(f.get("programme_id")) for f in fixtures], bool(force_fallback)],
        sort_keys=True, default=str,
    )
    return hashlib.md5(payload.encode("utf-8")).hexdigest()


def _founder_bundle(fixtures: list, profile_dict: dict, force_fallback: bool):
    """Every programme through the audit path once, plus the ranked shortlist.

    The shortlist is scored by `agent_core.matching` on the same programmes the audit
    produces, at each fixture's own as-of instant, so a row here and the scorecard
    there can never disagree.
    """
    if FOUNDER_PATH is None or not fixtures:
        return None
    key = _bundle_key(profile_dict, fixtures, force_fallback)
    cached = st.session_state.get("fp_bundle")
    if isinstance(cached, dict) and cached.get("key") == key:
        return cached
    programmes, snapshots, profiles, as_of, names, scores = [], {}, {}, {}, {}, {}
    for record in fixtures:
        pid = str(record.get("programme_id"))
        profile = _profile_for(profile_dict, record)
        try:
            result = pipeline.run_programme(profile, record,
                                            force_fallback=bool(force_fallback))
        except Exception as exc:
            st.caption(f"{pid}: the audit path failed ({type(exc).__name__}: {exc})")
            continue
        programme = result["programme"]
        programmes.append(programme)
        snapshots[pid] = result["snapshot"]
        profiles[pid] = profile
        as_of[pid] = pipeline.to_utc(record.get("expected_as_of_utc"))
        names[pid] = str(pipeline.g(programme, "name", default=record.get("name", pid)))
        scores[pid] = dict(result.get("scores") or {})
    if not programmes:
        return None
    try:
        ranked = FOUNDER_PATH.shortlist(
            profiles, programmes, as_of=as_of,
            chunk_maps={pid: pipeline.source_map(snap) for pid, snap in snapshots.items()},
        )
    except Exception as exc:
        st.warning(f"The shortlist could not be ranked: {type(exc).__name__}: {exc}")
        ranked = None
    bundle = {"key": key, "programmes": programmes, "snapshots": snapshots,
              "profiles": profiles, "ranked": ranked, "names": names, "scores": scores,
              "by_id": {str(pipeline.g(p, "programme_id", "id", default="")): p
                        for p in programmes}}
    st.session_state["fp_bundle"] = bundle
    return bundle


def _fp_tone(done: bool) -> str:
    """Green when the stage has run, amber while it is still waiting on the founder."""
    return "done" if done else "warn"


def founder_rail(res: dict, bundle: dict | None) -> None:
    """The founder path as a rail, in the same visual language as the audit stepper."""
    state = res.get("state")
    locked = bool(pipeline.g(pipeline.g(state, "checkpoint"), "locked", default=True))
    ranked = (bundle or {}).get("ranked")
    match_done = bool(ranked and len(ranked.rows))
    followups = len(pipeline.g(state, "followups", default=[]) or [])
    plans = [key for key in st.session_state if str(key).startswith("fp_plan_")]
    answers = pipeline.g(state, "founder_path", default={}) or {}
    business_done = bool((answers.get("business_model") or {}))
    models = (answers.get("business_model") or {}) if isinstance(answers, dict) else {}
    numbers = any(isinstance(model, dict) and
                  any(str(model.get(key, "") or "").strip() for key in ECONOMICS.INPUT_KEYS)
                  for model in models.values())
    tones = [_fp_tone(match_done), _fp_tone(bool(bundle)), _fp_tone(bool(plans)),
             _fp_tone(business_done), _fp_tone(business_done and numbers),
             _fp_tone(business_done and numbers), _fp_tone(followups > 0)]
    details = [
        f"{len(ranked.rows)} ranked" if match_done else "no ranking",
        "quotes only",
        "editable plan" if plans else "not proposed yet",
        "answered" if business_done else "not answered yet",
        "arithmetic" if numbers else "needs your numbers",
        "live" if numbers else "needs your numbers",
        f"{followups} recorded",
    ]
    cells = []
    for (number, label, _sub), tone, detail in zip(FOUNDER_STAGES, tones, details):
        cells.append(
            f'<div class="af-step {tone}"><span class="af-step-idx">{number}</span>'
            f"<strong>{label}</strong>{detail}</div>"
        )
    st.markdown('<div class="af-rail fp">' + "".join(cells) + "</div>",
                unsafe_allow_html=True)
    st.caption(
        "The founder path reads and asks; it never decides. A verdict, the action plan, "
        "the drill and every file export stay behind the human checkpoint"
        + (" (still locked on this run)." if locked else " (signed on this run).")
    )


def matching_panel(bundle: dict, res: dict, fixtures: list) -> None:
    ranked = (bundle or {}).get("ranked")
    st.markdown("#### Which programme first")
    if ranked is None or not ranked.rows:
        st.info("No shortlist yet: the ranking needs at least one programme with a rulebook.")
        return
    st.markdown("**Ranked on, in order:** " + " then ".join(ranked.basis) + ".")
    st.caption(
        "Every row is the core's own score for that programme, and every reason quotes the "
        "sentence that decided it. This is a ranking, not a verdict: run the audit and sign "
        "the checkpoint to get a GO / NO-GO."
    )
    fixture_ids = {str(f.get("programme_id")) for f in fixtures}
    for row in ranked.rows:
        with st.container(border=True):
            head, metrics = st.columns([3, 2])
            with head:
                tone = {"PASS": "ok", "CONDITIONAL": "warn", "FAIL": "bad"}.get(
                    row.eligibility, "neutral")
                st.markdown(
                    chip(f"RANK {row.rank}", "info")
                    + chip(row.eligibility, tone)
                    + f" **{html.escape(row.name)}**",
                    unsafe_allow_html=True,
                )
                st.markdown(html.escape(row.rank_reason))
                if row.deciding_quote:
                    st.markdown(
                        f'<div class="af-quote">[{html.escape(row.deciding_quote_id)}] '
                        f"{html.escape(row.deciding_quote)}</div>",
                        unsafe_allow_html=True,
                    )
                if row.deciding_note:
                    st.caption(row.deciding_note)
            with metrics:
                hours = "no deadline" if row.hours_left is None else f"{row.hours_left:.1f} h"
                st.markdown(
                    cell("Fit", f"{row.fit:.2f}",
                         f"[{row.f_low:.1f}, {row.f_high:.1f}] {row.band}")
                    + cell("Time feasibility", f"{row.t_feas:.1f}",
                           f"{row.hours_available:.1f} h vs {row.hours_required:.1f} h")
                    + cell("Deadline", hours, html.escape(row.deadline_raw or "-")),
                    unsafe_allow_html=True,
                )
            with st.expander("Why this rank", expanded=False):
                st.markdown(f"- **Eligibility** - {row.eligibility_reason}")
                st.markdown(f"- **Fit** - {row.fit_reason}")
                st.markdown(f"- **Time** - {row.time_reason}")
                st.markdown(f"- **Deadline** - {row.deadline_reason}")
                if row.vs_previous:
                    st.markdown(f"- **Against the row above** - {row.vs_previous}")
            if row.programme_id in fixture_ids:
                if st.button(f"Run the audit on {row.name}",
                             key=f"fp_audit_{row.programme_id}"):
                    record = next(f for f in fixtures
                                  if str(f.get("programme_id")) == row.programme_id)
                    try:
                        _execute_run(_profile_dict_for_audit(res), record,
                                     st.session_state.get("force_fallback", False))
                        st.rerun()
                    except Exception as exc:
                        st.error(f"{type(exc).__name__}: {exc}")


def _profile_dict_for_audit(res: dict) -> dict:
    profile = pipeline.g(res.get("state"), "profile")
    if profile is None:
        return dict(FARIS)
    return {
        "name": pipeline.g(profile, "name", default=FARIS["name"]),
        "age": pipeline.g(profile, "age", default=FARIS["age"]),
        "country": pipeline.g(profile, "country", default=FARIS["country"]),
        "entity_type": pipeline.g(profile, "entity_type", default=FARIS["entity_type"]),
        "enrolled_student": pipeline.g(profile, "enrolled_student", default=True),
        "team_size": pipeline.g(profile, "team_size", default=1),
        "hours_available": pipeline.g(profile, "hours_available", default=0.0),
        "monthly_budget": pipeline.g(profile, "monthly_budget", default=0.0),
        "evidence_items": {},
    }


def _programme_picker(bundle: dict, res: dict) -> str:
    ids = [str(pipeline.g(p, "programme_id", "id", default="")) for p in bundle["programmes"]]
    active = str((res.get("scores") or {}).get("programme_id", "") or "")
    default = ids.index(active) if active in ids else 0
    labels = [bundle["names"].get(pid, pid) for pid in ids]
    chosen = st.selectbox("Programme (founder path)", labels, index=default, key="fp_programme")
    return ids[labels.index(chosen)]


def _run_id(state) -> str:
    return str(pipeline.g(state, "run_id", default="run"))


def _gated_write_button(label: str, key: str, build) -> None:
    """A write that only happens when the checkpoint is signed off.

    The guard fires inside the core (`assert_unlocked('export')`) before any file is
    opened, so a locked run leaves nothing behind. The button reports which happened.
    """
    if st.button(label, key=key):
        try:
            written = build()
            st.success(f"Written to {written}")
        except Exception as exc:
            locked_type = pipeline.core("CheckpointLocked")
            if isinstance(exc, locked_type):
                st.error(
                    "CHECKPOINT LOCKED - the founder path can be read, but nothing it "
                    f"writes is available until a named human signs. ({exc})"
                )
            else:
                st.error(f"{type(exc).__name__}: {exc}")


def brief_panel(bundle: dict, pid: str) -> None:
    programme = bundle["by_id"].get(pid)
    snapshot = bundle["snapshots"].get(pid)
    if programme is None:
        st.info("Pick a programme above.")
        return
    st.markdown("#### Fund brief")
    st.caption(
        "What the fund gives, what it wants to know, what it will ask for later. Every "
        "line is the rulebook's own sentence with its [R-xx]; anything the rulebook does "
        "not say is listed as not stated."
    )
    brief = BRIEF.build_brief(programme, snapshot)
    top = st.columns(3)
    if brief.award:
        top[0].markdown(
            card("Award stated", f"{brief.award['amount']:,.0f} {brief.award['currency']}",
                 f"quoted from [{brief.award['quote_id']}]"
                 + (" / stated as a cap" if brief.award.get("is_cap") else ""), "neutral"),
            unsafe_allow_html=True)
    else:
        top[0].markdown(card("Award stated", "not stated",
                             "the rulebook names no amount", "neutral"),
                        unsafe_allow_html=True)
    top[1].markdown(
        card("Deadline", brief.deadline_raw or "not stated",
             f"quoted from [{brief.deadline_quote_id}]" if brief.deadline_quote_id
             else "no deadline sentence found", "neutral"),
        unsafe_allow_html=True)
    top[2].markdown(
        card("Quoted lines", str(brief.quote_count),
             f"{len(brief.not_stated)} section(s) not stated", "neutral"),
        unsafe_allow_html=True)

    st.markdown("**What the fund gives**")
    give_cols = st.columns(4)
    for column, (key, spec) in zip(give_cols, BRIEF.GIVES.items()):
        lines = brief.gives.get(key) or []
        with column:
            st.markdown(f"`{spec['label']}`")
            if not lines:
                st.markdown('<div class="af-ns">not stated</div>', unsafe_allow_html=True)
            for line in lines:
                st.markdown(
                    f'<div class="af-quote">[{html.escape(line.quote_id)}] '
                    f"{html.escape(line.text)}</div>", unsafe_allow_html=True)

    for label, lines in (("What it costs you", brief.costs),
                         ("What it wants to know about you", brief.wants_to_know),
                         ("What it will ask for later", brief.asks_later)):
        st.markdown(f"**{label}**")
        if not lines:
            st.markdown('<div class="af-ns">not stated in this rulebook</div>',
                        unsafe_allow_html=True)
        for line in lines:
            st.markdown(
                f'<div class="af-quote">[{html.escape(line.quote_id)}] '
                f"{html.escape(line.text)}</div>", unsafe_allow_html=True)

    if brief.not_stated:
        with st.expander(f"Not stated ({len(brief.not_stated)})", expanded=False):
            for item in brief.not_stated:
                st.markdown(f"- {item['statement']}")

    _gated_write_button(
        label="Write the fund brief to runs/", key=f"fp_brief_write_{pid}",
        build=lambda: FOUNDER_PATH.export_brief(
            pipeline.g(bundle.get("state"), "checkpoint"), brief,
            Path("runs") / _run_id(bundle.get("state")) / f"{pid}_brief.md"),
    )


def budget_panel(bundle: dict, pid: str, res: dict) -> None:
    programme = bundle["by_id"].get(pid)
    snapshot = bundle["snapshots"].get(pid)
    if programme is None:
        st.info("Pick a programme above.")
        return
    st.markdown("#### Budget plan")
    st.caption(
        "A proposal across the fund's own cost categories. Each line quotes the sentence "
        "that allows it, the total reconciles to the award, and a category the rulebook "
        "does not name is never treated as allowed. A plan for a human to edit, not a "
        "commitment."
    )
    stated = BUDGET.award_from_rulebook(programme, snapshot)
    detected = BUDGET.categories_from_rulebook(programme, snapshot)
    currency_default = ((stated or {}).get("currency")
                        or BUDGET.currency_from_rulebook(programme, snapshot) or "EUR")
    amount_default = float((stated or {}).get("amount") or 0.0)

    left, right = st.columns([2, 1])
    amount = left.number_input(
        "Award amount to plan against", min_value=0.0, max_value=10_000_000.0,
        value=amount_default, step=100.0, key=f"fp_award_{pid}",
        help=("Pre-filled from the rulebook when it states an amount; otherwise this is "
              "your own figure and the plan says so."),
    )
    currency = right.text_input("Currency", value=currency_default, key=f"fp_cur_{pid}")

    weights = {}
    eligible = {}
    if detected:
        st.markdown("**Cost categories the rulebook names**")
        for item in detected:
            row = st.columns([3, 1, 1])
            row[0].markdown(
                f"`{item['name']}` "
                + (", ".join(f"[{q}]" for q in item["rule_quote_ids"]) or ""))
            eligible[item["name"]] = row[1].checkbox(
                "eligible", value=bool(item["eligible"]), key=f"fp_el_{pid}_{item['name']}")
            weights[item["name"]] = row[2].number_input(
                "weight", min_value=0.0, max_value=100.0, value=float(item["weight"]),
                step=1.0, key=f"fp_w_{pid}_{item['name']}")
    else:
        st.info(
            "This rulebook names no cost category, so nothing can be quoted as allowed. "
            "Add your own below, or ask the funder which categories it funds."
        )

    extras = st.text_input(
        "Your own categories (comma separated)",
        value=st.session_state.get(f"fp_extra_{pid}", ""), key=f"fp_extra_{pid}",
        help="Anything you add has no rule behind it unless you tick the box below.",
    )
    allow_unquoted = st.checkbox(
        "Allocate to categories the rulebook does not name",
        value=False, key=f"fp_allow_{pid}",
        help="Off by default: a line with no rule gets zero. On: the line is marked as "
             "your own choice, still with no rule quoted.",
    )

    def _categories() -> list:
        out = []
        for item in detected:
            out.append({"name": item["name"],
                        "eligible": eligible.get(item["name"], item["eligible"]),
                        "weight": weights.get(item["name"], 1.0),
                        "rule_quote_ids": item["rule_quote_ids"],
                        "rule_quotes": item["rule_quotes"]})
        for name in [x.strip() for x in str(extras or "").split(",") if x.strip()]:
            out.append({"name": name, "eligible": True, "weight": 1.0})
        return out

    def _plan():
        return BUDGET.propose(
            amount, _categories(), currency=currency,
            general_rules=BUDGET.general_budget_rules(programme, snapshot),
            award_quote_id=str((stated or {}).get("quote_id") or ""),
            award_quote=str((stated or {}).get("quote") or ""),
            award_is_cap=bool((stated or {}).get("is_cap")),
            allow_unquoted=allow_unquoted,
        )

    # The plan is recomputed whenever an input changes, so the total on screen is always
    # the total for the amount, the weights and the categories above it - never a plan
    # left over from the previous numbers.
    signature = json.dumps([amount, currency, _categories(), bool(allow_unquoted)],
                           sort_keys=True, default=str)
    stored_plan = st.session_state.get(f"fp_plan_{pid}")
    if st.button("Propose plan", key=f"fp_plan_btn_{pid}"):
        stored_plan = {"signature": signature, "plan": _plan()}
        st.session_state[f"fp_plan_{pid}"] = stored_plan
    if not isinstance(stored_plan, dict) or stored_plan.get("signature") != signature:
        stored_plan = {"signature": signature, "plan": _plan()}
        st.session_state[f"fp_plan_{pid}"] = stored_plan
    plan = stored_plan["plan"]

    tone = "ok" if plan.reconciles else "warn"
    st.markdown(
        card("Total allocated", f"{plan.total:,.2f} {plan.currency or ''}",
             f"reconciles to {plan.award_amount:,.2f}"
             + ("" if plan.reconciles else " - NO"), tone),
        unsafe_allow_html=True,
    )
    rows = []
    for line in plan.lines:
        rows.append({
            "category": line.category,
            "amount": f"{line.amount:,.2f}",
            "share": f"{line.share_pct:.1f}%",
            "status": line.status,
            "rule": ", ".join(line.rule_quote_ids) or "-",
        })
    if rows:
        st.dataframe(rows, use_container_width=True, hide_index=True)
    for line in plan.lines:
        for quote_id, quote in zip(line.rule_quote_ids, line.rule_quotes):
            st.markdown(
                f'<div class="af-quote"><b>{html.escape(line.category)}</b> '
                f"[{html.escape(quote_id)}] {html.escape(quote)}</div>",
                unsafe_allow_html=True)
        if line.note:
            st.caption(f"{line.category}: {line.note}")
    for note in plan.notes:
        st.caption(f"plan note: {note}")

    _gated_write_button(
        label="Save the budget plan to a file", key=f"fp_budget_write_{pid}",
        build=lambda: FOUNDER_PATH.export_budget(
            pipeline.g(res.get("state"), "checkpoint"), plan,
            Path("runs") / _run_id(res.get("state")) / f"{pid}_budget.md",
            str(pipeline.g(programme, "name", default=""))),
    )


def business_model_panel(bundle: dict, pid: str, res: dict) -> None:
    programme = bundle["by_id"].get(pid)
    snapshot = bundle["snapshots"].get(pid)
    if programme is None:
        st.info("Pick a programme above.")
        return
    state = res.get("state")
    st.markdown("#### Business model")
    st.caption(
        "A fixed set of questions, answered by you, laid out against the fund's own "
        "criteria. Nothing here is generated: an unanswered question stays unanswered."
    )
    stored = FOUNDER_PATH.answers_for(state, pid)
    with st.form(f"fp_bm_form_{pid}"):
        answers = {}
        for spec in BUSINESS.QUESTIONS:
            answers[spec["id"]] = st.text_area(
                spec["question"], value=stored.get(spec["id"], ""), height=80,
                key=f"fp_bm_{pid}_{spec['id']}")
        answers.update(numbers_block(pid, stored))
        saved = st.form_submit_button("Save my answers and numbers")
    if saved:
        try:
            ECONOMICS.read_inputs(answers)
        except ValueError as exc:
            st.error(f"Not saved: {exc}")
            saved = False
    if saved:
        try:
            FOUNDER_PATH.record_answers(state, pid, answers)
            st.session_state["af_note"] = (
                "business-model answers and numbers saved on the run state")
            st.rerun()
        except Exception as exc:
            st.error(f"{type(exc).__name__}: {exc}")

    sheet = BUSINESS.build_sheet(programme, answers=stored, snapshot=snapshot)
    st.markdown(
        f"**Answered {sheet.answered} of {len(sheet.rows)}**"
        + (" - still open: " + ", ".join(
            BUSINESS.QUESTION_LABELS.get(key, key) for key in sheet.unanswered)
           if sheet.unanswered else "")
    )

    currency = (st.session_state.get(f"fp_cur_{pid}")
                or BUDGET.currency_from_rulebook(programme, snapshot) or "")
    economics_block(pid, stored, currency)
    criteria_block(pid, programme, stored, snapshot, currency)
    for row in sheet.rows:
        with st.container(border=True):
            st.markdown(f"**{row.question}**")
            if row.answered:
                st.markdown(f"> {row.answer}")
            else:
                st.markdown('<div class="af-ns">not answered yet</div>',
                            unsafe_allow_html=True)
            if row.criteria:
                st.caption("The fund asks about this in "
                           + ", ".join(f"[{c.quote_id}]" for c in row.criteria))
                for criterion in row.criteria[:2]:
                    st.markdown(
                        f'<div class="af-quote">[{html.escape(criterion.quote_id)}] '
                        f"{html.escape(criterion.text)}</div>", unsafe_allow_html=True)
            else:
                st.caption("The rulebook does not ask about this directly.")

    _gated_write_button(
        label="Write the business-model sheet to runs/", key=f"fp_bm_write_{pid}",
        build=lambda: FOUNDER_PATH.export_business_sheet(
            pipeline.g(state, "checkpoint"), sheet,
            Path("runs") / _run_id(state) / f"{pid}_business_model.md"),
    )


def founder_path_section(res: dict, fixtures: list, profile_dict: dict,
                         force_fallback: bool) -> None:
    """Everything a founder needs before applying, above the audit."""
    if FOUNDER_PATH is None and FOUNDER_PATH_STALE:
        return
    block_head("06", "Founder path", "the seven stages before you apply")
    if FOUNDER_PATH is None:
        st.warning(
            "The founder-path modules are not importable, so this section is off. "
            f"({FOUNDER_PATH_ERROR}) The audit below is unaffected."
        )
        return
    bundle = _founder_bundle(fixtures, profile_dict, force_fallback)
    if bundle is None:
        st.info("Add a fixture or paste a rulebook to start the founder path.")
        return
    bundle["state"] = res.get("state")
    founder_rail(res, bundle)

    pid = _programme_picker(bundle, res)
    refresh_panel(bundle, pid, res)
    tabs = st.tabs([
        "01 Match",
        "02 Brief",
        "03 Budget",
        "04 Model",
        "05 Use case",
        "06 Cost",
    ])
    with tabs[0]:
        matching_panel(bundle, res, fixtures)
    with tabs[1]:
        brief_panel(bundle, pid)
    with tabs[2]:
        budget_panel(bundle, pid, res)
    with tabs[3]:
        business_model_panel(bundle, pid, res)
    with tabs[4]:
        use_cases_panel(bundle, pid, res)
    with tabs[5]:
        costs_and_odds_panel(bundle, pid, res)


def followup_panel(res: dict) -> None:
    """The tracker that runs after the audit. Local state only: no email, no accounts."""
    if FOLLOWUP is None and FOUNDER_PATH_STALE:
        return
    state = res.get("state")
    block_head("07", "Follow-up", "what went out and what came back")
    st.caption(
        "What was submitted, when, to whom, what is next and when, and what came back. "
        "Stored on the run state and saved in state.json with everything else. This tool "
        "sends no email and touches no account."
    )
    if FOLLOWUP is None:
        st.warning(
            "The founder-path modules are not importable, so the tracker is off. "
            f"({FOUNDER_PATH_ERROR})"
        )
        return
    if state is None:
        st.info("Run the audit first: the tracker is stored on the run.")
        return
    rows = FOLLOWUP.to_rows(state)
    if rows:
        st.dataframe([{key: row[key] for key in ("programme", "submitted", "to",
                                                 "next_action", "due", "feedback")}
                      for row in rows],
                     use_container_width=True, hide_index=True)
    else:
        st.info("Nothing recorded yet. Add the first submission below.")

    actions = FOLLOWUP.next_actions(state)
    overdue = [row for row in actions if row["overdue"]]
    if overdue:
        st.warning(
            "Overdue: " + "; ".join(
                f"{row['programme_name'] or row['programme_id']} - {row['next_action']} "
                f"(due {row['next_action_due']}, {abs(row['days_left'])} day(s) late)"
                for row in overdue)
        )

    programmes = list((st.session_state.get("fp_bundle") or {}).get("names", {}).items())
    active = str((res.get("scores") or {}).get("programme_id", "") or "")
    if active in [pid for pid, _ in programmes]:
        programmes.sort(key=lambda item: item[0] != active)
    with st.form("fp_followup_form"):
        if programmes:
            labels = [name for _, name in programmes]
            chosen = st.selectbox("Programme", labels)
            programme_id = programmes[labels.index(chosen)][0]
        else:
            programme_id = st.text_input("Programme id", value="")
            chosen = programme_id
        submitted_at = st.text_input("Submitted on (YYYY-MM-DD)", value="",
                                     placeholder="2026-12-18")
        submitted_to = st.text_input("Submitted to", value="",
                                     placeholder="portal / person / address")
        next_action = st.text_input("Next action", value="")
        next_due = st.text_input("Next action due (YYYY-MM-DD)", value="",
                                 placeholder="2027-01-05")
        feedback = st.text_area("Feedback received", value="", height=70)
        recorded = st.form_submit_button("Record this submission")
    if recorded:
        try:
            entry = FOLLOWUP.new_entry(
                programme_id, programme_name=chosen, submitted_at=submitted_at,
                submitted_to=submitted_to, next_action=next_action,
                next_action_due=next_due, feedback=feedback)
            FOLLOWUP.add(state, entry)
            st.success(f"Recorded {entry.entry_id}.")
            st.rerun()
        except Exception as exc:
            st.error(f"{type(exc).__name__}: {exc}")

    if rows:
        with st.expander("Remove an entry", expanded=False):
            target = st.selectbox("Entry", [row["entry_id"] for row in rows],
                                  key="fp_followup_delete")
            if st.button("Remove", key="fp_followup_remove"):
                FOLLOWUP.remove(state, target)
                st.rerun()
        _gated_write_button(
            label="Write the follow-up tracker to runs/", key="fp_followup_write",
            build=lambda: FOUNDER_PATH.export_followups(
                pipeline.g(state, "checkpoint"), state,
                Path("runs") / _run_id(state) / "followups.md"),
        )


# --------------------------------------------------------------------------- #
# 0b. the numbers, the use cases and the best case
# --------------------------------------------------------------------------- #
def numbers_block(pid: str, stored: dict) -> dict:
    """The four numbers the arithmetic runs on. Text inputs, so an empty one stays empty.

    A blank box is not a zero: it is an input the founder has not answered, and every
    figure that needs it is reported as blocked instead of being computed from a guess.
    """
    st.markdown("**Your numbers** (every figure below is computed from these)")
    columns = st.columns(4)
    raw = {}
    for column, spec in zip(columns, ECONOMICS.INPUTS):
        raw[spec["key"]] = column.text_input(
            spec["label"], value=str(stored.get(spec["key"], "") or ""),
            placeholder=f"e.g. {spec['example']:g}", key=f"fp_num_{pid}_{spec['key']}",
            help="Your own assumption, not a market figure. Leave it empty and the "
                 "calculations that need it say so.")
    return raw


def economics_block(pid: str, answers: dict, currency: str) -> dict:
    """The computed figures, what is blocked, and the fund's own bars beside them."""
    computed = FOUNDER_PATH.economics(answers, currency=currency)
    figures = computed["figures"]
    computed_count = sum(1 for figure in figures if figure["status"] == "computed")
    st.markdown(f"**Computed from your numbers** {chip(str(computed_count), 'ok')} "
                f"{chip(str(len(computed['blocked'])), 'warn') if computed['blocked'] else ''}",
                unsafe_allow_html=True)
    rows = []
    for figure in figures:
        rows.append({
            "figure": figure["label"],
            "value": (f"{figure['value']:,.2f}" if figure["status"] == "computed"
                      else "blocked"),
            "unit": figure["unit"],
            "formula": figure["formula"] or figure["reason"],
            "basis": figure["basis"],
        })
    st.dataframe(rows, use_container_width=True, hide_index=True)
    for figure in computed["blocked"]:
        if figure["missing"]:
            st.caption(
                f"{figure['label']} is blocked: needs "
                + ", ".join(ECONOMICS.INPUT_LABELS.get(key, key) for key in figure["missing"])
                + f" ({figure['reason']}).")
        else:
            st.caption(f"{figure['label']} is blocked: {figure['reason']}.")
    return computed


def criteria_block(pid: str, programme, answers: dict, snapshot, currency: str) -> None:
    """Every fund rule that sets a bar, with the founder's number beside it."""
    checks = FOUNDER_PATH.criteria(programme, answers, snapshot=snapshot,
                                   currency=currency)
    st.markdown("**The fund's own bars, beside your number**")
    if not checks:
        st.markdown('<div class="af-ns">this rulebook states no revenue, customer or '
                    'timeline bar this tool can compare</div>', unsafe_allow_html=True)
        return
    for check in checks:
        with st.container(border=True):
            tone = ("ok" if check.clears else "bad") if check.clears is not None else "warn"
            verdict = ("clears" if check.clears else "does not clear") \
                if check.clears is not None else check.status
            st.markdown(chip(f"[{check.quote_id}]", "neutral") + chip(verdict, tone)
                        + f" **{check.kind}**", unsafe_allow_html=True)
            st.markdown(
                f'<div class="af-quote">[{html.escape(check.quote_id)}] '
                f"{html.escape(check.quote)}</div>", unsafe_allow_html=True)
            st.markdown(html.escape(check.arithmetic))
            if check.what_must_be_true:
                st.caption(f"what has to be true: {check.what_must_be_true}")
            st.caption(f"basis: {check.basis}")


def use_cases_panel(bundle: dict, pid: str, res: dict) -> None:
    programme = bundle["by_id"].get(pid)
    snapshot = bundle["snapshots"].get(pid)
    state = res.get("state")
    if programme is None:
        st.info("Pick a programme above.")
        return
    st.markdown("#### Use cases and the best case")
    st.caption(
        "Use cases are drawn from the rulebook's own language plus your own answers, and "
        "each one is a suggestion to edit, not a claim. The best case is arithmetic: what "
        "the award buys, what is due when, and what your numbers reach by the rulebook's "
        "own milestone."
    )
    answers = FOUNDER_PATH.answers_for(state, pid)
    currency = (st.session_state.get(f"fp_cur_{pid}")
                or BUDGET.currency_from_rulebook(programme, snapshot) or "")
    award = st.session_state.get(f"fp_award_{pid}")
    cases = FOUNDER_PATH.use_cases(programme, answers, snapshot=snapshot,
                                   currency=currency)
    st.markdown(f"**Use cases** {chip(str(len(cases)), 'neutral')}", unsafe_allow_html=True)
    if not cases:
        st.info("The rulebook names nothing this tool can turn into a use case.")
    for index, item in enumerate(cases, start=1):
        with st.container(border=True):
            tone = "bad" if item.status == "blocked" else "warn"
            st.markdown(chip(f"{index}", "neutral") + chip(item.status, tone)
                        + chip(f"[{item.rule_quote_id}]", "neutral"),
                        unsafe_allow_html=True)
            if item.sentence:
                st.markdown(f"> {item.sentence}")
            else:
                st.markdown('<div class="af-ns">blocked: no sentence yet</div>',
                            unsafe_allow_html=True)
            st.markdown(
                f'<div class="af-quote">[{html.escape(item.rule_quote_id)}] '
                f"{html.escape(item.rule_quote)}</div>", unsafe_allow_html=True)
            if item.note:
                st.caption(item.note)

    case = FOUNDER_PATH.best_case(programme, answers, award_amount=award,
                                  snapshot=snapshot, currency=currency)
    st.markdown("**Best case**")
    cards = st.columns(3)
    cards[0].markdown(
        card("Award in", f"{case.award_amount:,.2f} {case.currency}".strip(),
             "from the rulebook, or the amount you typed", "neutral"),
        unsafe_allow_html=True)
    cards[1].markdown(
        card("Milestones", str(len(case.milestones)),
             "dates the rulebook itself sets" if case.milestones else "none stated",
             "neutral"),
        unsafe_allow_html=True)
    cards[2].markdown(
        card("Blocked", str(len(case.blocked)),
             "what the numbers cannot reach yet" if case.blocked else "nothing blocked",
             "warn" if case.blocked else "ok"),
        unsafe_allow_html=True)

    if case.buys:
        st.markdown("**What the award buys**")
        st.dataframe([{"category": row["category"],
                       "amount": f"{row['amount']:,.2f}",
                       "rule": row["rule_quote_id"] or "-"} for row in case.buys],
                     use_container_width=True, hide_index=True)
    if case.deliverables:
        st.markdown("**What you have to deliver, and by when**")
        st.dataframe([{"deliverable": row["text"][:120], "stage": row["stage"],
                       "due": row["due"] or "-", "rule": row["quote_id"],
                       "note": row["note"]} for row in case.deliverables],
                     use_container_width=True, hide_index=True)
    for milestone in case.milestones:
        st.markdown(
            f"- Milestone **{milestone['label']}** within {milestone['months']} months"
            + (f", by {milestone['date']}" if milestone["date"] else "")
            + f" ([{milestone['quote_id']}]) - {milestone['arithmetic']}")
    if case.projection:
        st.markdown("**What your numbers reach by then**")
        st.dataframe([{"projection": row["label"], "value": f"{row['value']:,.2f}",
                       "formula": row["formula"], "basis": row["basis"]}
                      for row in case.projection],
                     use_container_width=True, hide_index=True)
    for row in case.blocked:
        st.caption(
            f"blocked: {row['reason']}"
            + (f" (missing: {', '.join(row['missing'])})" if row["missing"] else ""))
    st.markdown(
        "**After the programme** - "
        + (f"[{case.next_round['quote_id']}] {case.next_round['quote']}"
           if case.next_round.get("stated") else "not stated in the rulebook"),
    )
    st.caption(case.next_round.get("note", ""))
    for note in case.notes:
        st.caption(note)

    _gated_write_button(
        label="Write the use cases and best case to runs/", key=f"fp_uc_write_{pid}",
        build=lambda: FOUNDER_PATH.export_use_cases(
            pipeline.g(state, "checkpoint"), cases, case,
            Path("runs") / _run_id(state) / f"{pid}_use_cases.md",
            str(pipeline.g(programme, "name", default=""))),
    )


# --------------------------------------------------------------------------- #
# 0c. refresh the rulebook, then the cost and the odds
# --------------------------------------------------------------------------- #
def refresh_panel(bundle: dict, pid: str, res: dict) -> None:
    """Re-read the programme's own source URL and say what changed, if anything."""
    programme = bundle["by_id"].get(pid)
    if programme is None:
        return
    source_url = str(pipeline.g(programme, "source_url", default="") or "")
    with st.expander("Refresh this rulebook from its source URL", expanded=False):
        st.caption(
            "One page, plain HTTP, no key and no login. The page is re-read, its "
            "sentences are compared with the snapshot this run was scored on, and any "
            "[R-xx] that moved is named along with what it does to the scores. If the "
            "page cannot be read, the old snapshot stays and its age is shown."
        )
        url = st.text_input("Source URL", value=source_url, key=f"fp_refresh_url_{pid}")
        checked = st.session_state.get(f"fp_refresh_{pid}")
        if st.button("Check the source now", key=f"fp_refresh_btn_{pid}"):
            profile = bundle["profiles"].get(pid) or _profile_for(_profile_dict_for_audit(res),
                                                                  {})
            with st.spinner("Fetching the page"):
                checked = FOUNDER_PATH.refresh(programme, profile, url=url,
                                               snapshot=bundle["snapshots"].get(pid))
            st.session_state[f"fp_refresh_{pid}"] = checked
        if checked is None:
            st.caption(
                f"Snapshot on this run: fetched "
                f"{pipeline.iso(pipeline.g(bundle['snapshots'].get(pid), 'fetched_at_utc'))}"
                + " - nothing has been re-checked yet."
            )
            return
        tone = {"changed": "bad", "no change": "ok", "fetched": "ok"}.get(
            str(checked.status), "warn")
        st.markdown(chip(str(checked.status).upper(), tone)
                    + (chip(f"HTTP {checked.http_status}", "neutral")
                       if checked.http_status else ""), unsafe_allow_html=True)
        st.markdown(f"- URL: `{checked.url or '(none)'}`")
        if checked.old_age_days is not None:
            st.markdown(f"- Snapshot age before this check: {checked.old_age_days} day(s)")
        if checked.note:
            st.markdown(f"- {checked.note}")
        if checked.is_change:
            st.markdown("**What changed**")
            for item in checked.changes.get("changed", []):
                st.markdown(f"- `[{item['old_id']}]` reworded to `[{item['new_id']}]` "
                            f"(similarity {item['similarity']})")
                st.markdown(f'<div class="af-quote">before: '
                            f"{html.escape(item['old_text'])}</div>", unsafe_allow_html=True)
                st.markdown(f'<div class="af-quote">after: '
                            f"{html.escape(item['new_text'])}</div>", unsafe_allow_html=True)
            for item in checked.changes.get("removed", []):
                st.markdown(f"- `[{item['id']}]` removed: {html.escape(item['text'])}")
            for item in checked.changes.get("added", []):
                st.markdown(f"- `[{item['id']}]` added: {html.escape(item['text'])}")
            before, after = checked.score_before, checked.score_after
            st.markdown(
                cell("Gate before", str(before.get("gate", "-")), "")
                + cell("Gate after", str(after.get("gate", "-")), "")
                + cell("F_prog before", f"{float(before.get('f_prog') or 0):.2f}", "")
                + cell("F_prog after", f"{float(after.get('f_prog') or 0):.2f}", ""),
                unsafe_allow_html=True,
            )
            if checked.affected_rows:
                st.markdown("**Rows a human has to look at again**")
                for row in checked.affected_rows:
                    st.markdown(f"- `{row['row_id']}` `[{row['quote_id']}]` "
                                f"{row['kind']}: {row['what']}")
        _gated_write_button(
            label="Write the refresh report to runs/", key=f"fp_refresh_write_{pid}",
            build=lambda: FOUNDER_PATH.export_refresh(
                pipeline.g(res.get("state"), "checkpoint"), checked,
                Path("runs") / _run_id(res.get("state")) / f"{pid}_refresh.md",
                str(pipeline.g(programme, "name", default=""))),
        )


def costs_and_odds_panel(bundle: dict, pid: str, res: dict) -> None:
    """What applying costs, and the three outcomes with their expected value."""
    programme = bundle["by_id"].get(pid)
    snapshot = bundle["snapshots"].get(pid)
    state = res.get("state")
    if programme is None:
        st.info("Pick a programme above.")
        return
    st.markdown("#### What it costs, and the odds")
    st.caption(
        "Cost, not price: what you expect to spend to apply, itemised and editable. Then "
        "three named outcomes with the probability you give each one, and the expected "
        "value across all three. Everything below recomputes as you change a number."
    )
    currency = (st.session_state.get(f"fp_cur_{pid}")
                or BUDGET.currency_from_rulebook(programme, snapshot) or "")
    stored = FOUNDER_PATH.answers_for(state, pid)

    st.markdown("**What applying costs you**")
    columns = st.columns(4)
    cost_answers = {}
    for column, spec in zip(columns, COSTS.INPUTS):
        cost_answers[spec["key"]] = column.text_input(
            spec["label"], value=str(stored.get(spec["key"], "") or ""),
            placeholder=f"e.g. {spec['example']:g}", key=f"fp_cost_{pid}_{spec['key']}")
    compliance_key = COSTS.COMPLIANCE_INPUT["key"]
    cost_answers[compliance_key] = st.text_input(
        COSTS.COMPLIANCE_INPUT["label"],
        value=str(stored.get(compliance_key, "") or ""),
        placeholder="e.g. 0 - counted only in the winning case, never in the cost to apply",
        key=f"fp_cost_{pid}_{compliance_key}")
    extras_text = st.text_area(
        "Any other line, one per line as 'label = amount'", value="", height=70,
        key=f"fp_cost_extra_{pid}", placeholder="visa fee = 60")
    extra_lines = []
    extras_error = ""
    if str(extras_text or "").strip():
        try:
            extra_lines = COSTS.parse_extra_lines(extras_text)
        except ValueError as exc:
            extras_error = str(exc)

    award = st.session_state.get(f"fp_award_{pid}")
    if award in (None, ""):
        stated = BUDGET.award_from_rulebook(programme, snapshot)
        award = float((stated or {}).get("amount") or 0.0)
    costs = FOUNDER_PATH.costs(cost_answers, currency=currency,
                               extra_lines=extra_lines, award_amount=award)
    if extras_error:
        st.error(extras_error)
    rows = []
    for line in costs["lines"]:
        rows.append({"line": line["label"],
                     "amount": ("blocked" if line["amount"] is None
                                else f"{line['amount']:,.2f}"),
                     "how": line["formula"] or line["note"]})
    st.dataframe(rows, use_container_width=True, hide_index=True)
    st.markdown(
        card("Total cost to apply",
             "blocked" if costs["total"] is None
             else f"{costs['total']:,.2f} {currency}".strip(),
             costs["total_formula"] if costs["total"] is None
             else (costs["share_formula"] or "the sum of the lines above"),
             "warn" if costs["total"] is None else "neutral"),
        unsafe_allow_html=True,
    )
    if costs.get("win_only_total"):
        st.caption(f"Only if you win: {costs['win_only_total']:,.2f} {currency} "
                   f"({costs['win_only_formula']}), taken off the winning outcome and "
                   f"never added to the cost to apply.")
    for line in costs["blocked"]:
        st.caption(f"{line['label']} is blocked: {line['note']}.")

    st.markdown("**Three outcomes, and what they are worth**")
    scores = (bundle.get("scores") or {}).get(pid) or {}
    if not scores:
        scores = {"gate": "NOT_ASSESSED", "c_gen": 0.0, "c_leg": 0.0}
    with st.expander("How the default probabilities are built, and how to change them",
                     expanded=False):
        st.caption(
            "These are the tool's own starting constants, not measured win rates. They "
            "only build the starting point below; every probability is yours to "
            "overwrite, and changing a constant changes nothing you have already set."
        )
        constant_columns = st.columns(4)
        constants = {}
        for column, key in zip(constant_columns, SCENARIOS.DEFAULT_CONSTANTS):
            constants[key] = column.number_input(
                SCENARIOS.CONSTANT_LABELS[key] + " (%)", min_value=0.0, max_value=100.0,
                value=round(float(SCENARIOS.DEFAULT_CONSTANTS[key]) * 100.0, 1),
                step=1.0, key=f"fp_const_{pid}_{key}")
    defaults = SCENARIOS.default_probabilities(str(scores.get("gate", "NOT_ASSESSED")),
                                              float(scores.get("c_gen", 0.0) or 0.0),
                                              float(scores.get("c_leg", 0.0) or 0.0),
                                              constants=constants)
    st.caption("Starting point from this run's own scores: " + defaults["formula"])
    st.caption(defaults["basis"])

    probability_inputs = {}
    columns = st.columns(3)
    for column, spec in zip(columns, SCENARIOS.OUTCOMES):
        probability_inputs[spec["key"]] = column.number_input(
            f"{spec['label']} (%)", min_value=0.0, max_value=100.0,
            value=round(float(defaults[spec["key"]]) * 100.0, 1), step=1.0,
            key=f"fp_prob_{pid}_{spec['key']}")
    forecast = FOUNDER_PATH.forecast(
        programme, scores, award_amount=award, cost_total=costs["total"],
        probabilities={key: float(value) / 100.0
                      for key, value in probability_inputs.items()},
        snapshot=snapshot, currency=currency,
        compliance_cost=costs.get("win_only_total"), constants=constants)

    if not forecast["probabilities_ok"]:
        st.warning(
            f"Your probabilities sum to {forecast['probabilities_sum']}. The expected "
            "value below is computed from them as they stand, so it is only as meaningful "
            "as that total."
        )
    cards = st.columns(3)
    for column, outcome in zip(cards, forecast["outcomes"]):
        value = ("blocked" if outcome["value"] is None
                 else f"{outcome['value']:,.2f} {currency}".strip())
        column.markdown(
            card(f"{outcome['probability']:.0%} - {outcome['label']}", value,
                 outcome["formula"] or outcome["note"],
                 "ok" if (outcome["value"] or 0) > 0 else "warn"),
            unsafe_allow_html=True)
    st.markdown(
        card("Expected value",
             "blocked" if forecast["expected_value"] is None
             else f"{forecast['expected_value']:,.2f} {currency}".strip(),
             forecast["expected_formula"] or "needs the award and the cost total",
             "ok" if (forecast["expected_value"] or 0) > 0 else "bad"),
        unsafe_allow_html=True,
    )
    if forecast.get("low_probability_warning"):
        st.warning(forecast["low_probability_warning"])

    show_advice = st.toggle(
        "Show a go / no-go suggestion built from my numbers",
        value=False, key=f"fp_advice_on_{pid}")
    if show_advice:
        floor = st.number_input(
            "The lowest chance you would still apply at (%)", min_value=0.0,
            max_value=100.0, value=round(
                float(SCENARIOS.LOW_PROBABILITY_FLOOR) * 100.0, 1),
            step=1.0, key=f"fp_advice_floor_{pid}")
        advice = FOUNDER_PATH.go_no_go(forecast, str(scores.get("gate", "NOT_ASSESSED")),
                                       probability_floor=float(floor) / 100.0,
                                       currency=currency)
        st.markdown("**What the three checks said**")
        advice_columns = st.columns(3)
        for column, check in zip(advice_columns, advice["checks"]):
            mark = {True: "yes", False: "no", None: "not settled"}[check["ok"]]
            column.markdown(
                card(check["name"], mark, check["said"],
                     "ok" if check["ok"] is True else
                     ("bad" if check["ok"] is False else "warn")),
                unsafe_allow_html=True)
        st.markdown(advice["line"])
        st.caption(advice["basis"])
        st.caption("Nothing here is unlocked by this suggestion: the checkpoint is still "
                   "the only thing that unlocks a verdict, a drill or an export.")

    defect = forecast.get("defect")
    if defect:
        st.markdown(
            chip("THE DEFECT THAT WOULD SINK IT", "bad")
            + f" **{html.escape(defect['row_id'])}** `[{html.escape(defect['quote_id'])}]` "
            + html.escape(defect["kind"]), unsafe_allow_html=True)
        st.markdown(
            f'<div class="af-quote">[{html.escape(defect["quote_id"])}] '
            f"{html.escape(defect['quote'])}</div>", unsafe_allow_html=True)
        st.caption(f"{defect['reason']} - fix this before you spend the hours.")
    else:
        st.caption("No blocking defect was found in this audit, so the rejection case "
                   "is about the field, not about the rulebook.")
    for outcome in forecast["outcomes"]:
        if outcome["status"] == "blocked":
            st.caption(f"{outcome['label']} is blocked: needs "
                       + ", ".join(outcome["missing"]) + ".")

    _gated_write_button(
        label="Write the cost and outcomes to runs/", key=f"fp_odds_write_{pid}",
        build=lambda: FOUNDER_PATH.export_forecast(
            pipeline.g(state, "checkpoint"), forecast,
            Path("runs") / _run_id(state) / f"{pid}_outcomes.md",
            str(pipeline.g(programme, "name", default=""))),
    )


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
        listed = ", ".join(str(row) for row in resolved_ids)
        st.markdown(
            f"Resolvable blockers: {len(resolved_ids)} ({listed}) - closing these is what "
            "moves the fit from now to blockers resolved."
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
    if st.button("Also save audit_report.md to disk", use_container_width=True):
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
        initial_sidebar_state="collapsed",
    )
    st.markdown(theme_css(current_theme()), unsafe_allow_html=True)
    theme_switch()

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

    # Recompute the moment an input that feeds the audit changes, so the state colours on
    # screen always belong to the inputs the user is looking at. The computation itself is
    # the same call as the Run button; only when it happens has changed.
    if record is not None:
        programme_key = str(record.get("programme_id") or "")
        if programme_key.startswith("pasted-"):
            programme_key = "pasted"  # a pasted rulebook gets a fresh id every rerun
        signature = json.dumps(
            {
                "programme": programme_key,
                "raw": record.get("raw_text") or "",
                "deadline": record.get("deadline_raw") or "",
                "timezone": record.get("timezone") or "",
                "profile": profile_dict,
                "fallback": bool(force_fallback),
            },
            sort_keys=True, default=str,
        )
        if st.session_state.get("af_signature") != signature:
            st.session_state["af_signature"] = signature
            try:
                with st.spinner("Ingest -> extract -> verify -> score"):
                    _execute_run(profile_dict, record, force_fallback)
            except pipeline.CoreUnavailable as exc:
                st.sidebar.error(f"agent_core is incomplete: {exc}")
            except pipeline.CoreContractError as exc:
                st.sidebar.error(f"agent_core contract mismatch: {exc}")
            except Exception as exc:
                st.sidebar.error(f"{type(exc).__name__}: {exc}")

    res = st.session_state.get("af_result")
    if not res:
        st.info(
            "Pick a programme in the sidebar and press **Run pipeline**. The first screen then "
            "shows the verdict, one line of why, the deadline, and the whole audit trail behind "
            "one control."
        )
        return

    state = res.get("state")
    checkpoint = pipeline.g(state, "checkpoint")
    locked = bool(pipeline.g(checkpoint, "locked", default=True))
    try:
        pending_list = list(
            pipeline.pending_rows(state, fallback=res.get("blockers"), warnings=[])
        )
    except Exception:
        pending_list = list(res.get("blockers") or [])
    pending_n = len(pending_list)
    scores = res.get("scores") or {}
    verified_n = len(res.get("verified_items") or []) or (
        int(scores.get("verified_requirements") or 0) + int(scores.get("verified_hard_rules") or 0)
    )
    dropped_n = len(res.get("dropped") or [])

    # One screen, one verdict, one control. Everything the judge used to scroll past now
    # lives inside that control, in the same order and with the same numbers.
    kept_rows, lost_rows = citation_rows(res)
    first_screen(res, verified_n, pending_n)
    trail_label = (
        f"**Show the audit trail** \u00b7 {verified_n} rules verified \u00b7 "
        f"{pending_n} pending \u00b7 checkpoint {'locked' if locked else 'signed'}"
    )
    with st.expander(trail_label, expanded=False, key="audit_trail"):
        if st.session_state.get("af_note"):
            st.caption(st.session_state["af_note"])

        with st.container(key="blk_evidence"):
            block_head("01", "Audit evidence", audit_meta(res, verified_n, dropped_n))
            pipeline_stepper(res)
            status_strip(res)

        with st.container(key="blk_scorecard"):
            block_head("02", "Scorecard", "gate \u00b7 compliance \u00b7 fit \u00b7 band")
            scorecard(res)

        with st.container(key="blk_requirements"):
            citation_audit(res, kept_rows, lost_rows)

        with st.container(key="blk_checkpoint"):
            locked = checkpoint_panel(res)

        with st.container(key="blk_result"):
            block_head("05", "Final result", "what the trail adds up to")
            closing_result(result_counts(kept_rows, lost_rows))

        if FOUNDER_PATH is not None or not FOUNDER_PATH_STALE:
            with st.container(key="blk_founder"):
                founder_path_section(res, fixtures, profile_dict, force_fallback)

        if FOLLOWUP is not None or not FOUNDER_PATH_STALE:
            with st.container(key="blk_followup"):
                followup_panel(res)

        with st.container(key="blk_outputs"):
            block_head(
                "08",
                "Gated outputs",
                "unlocked by the sign-off above" if locked else "signed: all three are open",
            )
            tabs = st.tabs(["Action plan", "Gap drill", "Export"])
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

    page_foot(res)


if __name__ == "__main__":
    main()
