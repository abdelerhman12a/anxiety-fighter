"""Integration tests: the UI half driving the core the way the core expects.

`tests/test_core.py` covers the core itself and is untouched. These tests cover the
seam where the two halves meet: extraction -> verify -> scoring.evaluate ->
checkpoint.pending_items -> sign-off -> export, plus the Streamlit panel rendering
the same numbers the CLI replay prints.
"""
from __future__ import annotations

import json
import pathlib
import sys

import pytest

ROOT = pathlib.Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

import demo_replay as pipeline  # noqa: E402
from agent_core import checkpoint, extract, ingest  # noqa: E402
from agent_core.models import CheckpointLocked, Evidence  # noqa: E402

RUNS = ROOT / "runs" / "test"


def fixture(programme_id: str) -> dict:
    for record in pipeline.load_fixtures():
        if record["programme_id"] == programme_id:
            return record
    raise AssertionError(f"no fixture {programme_id}")


def run(programme_id: str) -> dict:
    record = fixture(programme_id)
    return pipeline.run_programme(
        pipeline.base_profile(record), record, runs_dir=RUNS
    )


# --------------------------------------------------------------------- scoring
def test_hetic_worked_example_numbers_through_the_ui_path():
    """The dossier's worked example, produced by the panel's own code path."""
    record = fixture("hetic-2026")
    result = run("hetic-2026")
    scores = result["scores"]
    expected = record["expected_scores"]
    assert scores["gate"] == expected["E"] == "PASS"
    assert scores["c_gen"] == expected["C_gen"] == 54.17
    assert scores["c_leg"] == expected["C_leg"] == 86.36
    assert scores["b_leg"] is expected["B_leg"] is True
    assert scores["t_feas"] == expected["T_feas"] == 100.0
    assert scores["f_prog"] == expected["F_prog"] == 76.56
    assert scores["f_low"] <= scores["f_prog"] <= scores["f_high"]


def test_eu_deeptech_fails_the_gate_off_r04():
    record = fixture("eu-deeptech-seed")
    result = run("eu-deeptech-seed")
    scores = result["scores"]
    assert scores["gate"] == record["expected_scores"]["E"] == "FAIL"
    assert scores["f_prog"] == record["expected_scores"]["F_prog"] == 0.0
    failing = set(scores["failing_hard_rules"])
    assert failing
    assert {rule.quote_id for rule in result["verified_hard_rules"]
            if rule.id in failing} >= {"R-04"}


def test_every_fixture_scores_from_real_rows_not_empty_lists():
    """Regression: the UI used to re-verify already-verified rows and drop them all."""
    for record in pipeline.load_fixtures():
        result = run(record["programme_id"])
        assert result["verified_requirements"], record["programme_id"]
        assert result["verified_hard_rules"], record["programme_id"]
        assert result["scores"]["c_gen"] > 0.0, record["programme_id"]
        assert result["dropped"] == [], record["programme_id"]


def test_scoring_uses_the_core_entry_point():
    """The score dict must be the core's evaluate() report, not a re-derivation."""
    result = run("hetic-2026")
    report = result["state"].scores["hetic-2026"]
    assert report["F_prog"] == result["scores"]["f_prog"]
    assert report["C_gen"] == result["scores"]["c_gen"]
    assert set(report) >= {"E", "C_gen", "C_leg", "B_leg", "T_feas", "F_prog",
                           "F_low", "F_high", "band", "gate_rows", "rubric_inputs"}


# ------------------------------------------------------------------- checkpoint
def test_pending_items_reaches_the_rows_through_the_programme():
    result = run("hetic-2026")
    state = result["state"]
    programme = state.programmes[0]
    expected = [
        req.id for req in programme.requirements
        if req.evidence in (Evidence.MISSING, Evidence.UNCLEAR)
    ] + [rule.id for rule in programme.hard_rules if rule.satisfied is not True]
    assert checkpoint.pending_items(state) == expected
    assert expected


def test_every_fixture_shows_its_real_pending_decisions():
    """The checkpoint must never be empty: an empty list means nothing to review."""
    for record in pipeline.load_fixtures():
        result = run(record["programme_id"])
        rows = pipeline.pending_rows(result["state"])
        known = {
            row.id for row in result["state"].programmes[0].requirements
        } | {
            rule.id for rule in result["state"].programmes[0].hard_rules
        }
        assert rows, record["programme_id"]
        for row in rows:
            assert row["row_id"] in known, (record["programme_id"], row["row_id"])
            assert row["quote_id"] not in ("", "UNKNOWN"), row
            assert row["status"] in ("MISSING", "UNCLEAR", "BLOCKED"), row
            assert row["label"], row


def test_checkpoint_blocks_every_gated_action_until_sign_off():
    result = run("hetic-2026")
    state = result["state"]
    rows = pipeline.pending_rows(state)
    for action in ("export", "drill", "verdict"):
        proof = pipeline.guard_proof(state.checkpoint, action)
        assert proof["blocked"] is True, action
        assert proof["type"] == "CheckpointLocked"
    # signing off with an undecided row is refused by the core
    with pytest.raises(ValueError):
        checkpoint.sign_off(state.checkpoint, "Faris", [row["row_id"] for row in rows])
    # a short rationale is refused, a real one is recorded against the real row id
    with pytest.raises(Exception):
        checkpoint.record_decision(state.checkpoint, rows[0]["row_id"], "override", "nope")
    applied = pipeline.apply_decisions(
        state, [(row["row_id"], "confirm", "") for row in rows]
    )
    assert applied["ok"]
    assert set(state.checkpoint.decisions) == {row["row_id"] for row in rows}
    info = pipeline.sign_off_state(state, "Faris")
    assert info["locked"] is False
    assert pipeline.guard_proof(state.checkpoint, "export")["blocked"] is False
    assert pipeline.guard_proof(state.checkpoint, "drill")["blocked"] is False


def test_pending_rows_tolerates_a_core_that_returns_objects():
    """The core returns ids today; an object-returning core must still render."""

    class Row:
        row_id = "G-99"
        text = "object row"
        quote_id = "R-07"

    original = pipeline.core("pending_items")
    pipeline._CORE["pending_items"] = lambda state: [Row()]
    try:
        rows = pipeline.pending_rows(run("hetic-2026")["state"])
    finally:
        pipeline._CORE["pending_items"] = original
    assert rows == [{"row_id": "G-99", "label": "object row", "status": "PENDING",
                     "quote_id": "R-07", "kind": "", "detail": ""}]


# ------------------------------------------------------------------ extraction
def test_build_extraction_keeps_verified_rows_and_drops_fabricated_quotes():
    record = fixture("hetic-2026")
    snapshot_obj = ingest.snapshot(record["raw_text"], record["source_url"],
                                   programme_id=record["programme_id"],
                                   name=record["name"])
    payload = record["expected_extraction"]
    good = extract.build_extraction(snapshot_obj, payload)
    assert len(good.requirements) == len(payload["requirements"])
    assert len(good.hard_rules) == len(payload["hard_rules"])
    assert good.dropped == []

    tampered = json.loads(json.dumps(payload))
    tampered["requirements"][0]["verbatim_quote"] = "applicants must wire us 50000 euro"
    bad = extract.build_extraction(snapshot_obj, tampered)
    assert len(bad.requirements) == len(payload["requirements"]) - 1
    assert [item.reason for item in bad.dropped] == ["LOW_OVERLAP"]
    assert all(item.id != payload["requirements"][0]["id"] for item in bad.requirements)


def test_build_extraction_rejects_a_payload_without_the_two_lists():
    record = fixture("hetic-2026")
    snapshot_obj = ingest.snapshot(record["raw_text"], record["source_url"])
    with pytest.raises(ValueError):
        extract.build_extraction(snapshot_obj, {"requirements": []})


# ---------------------------------------------------------------------- export
def test_audit_report_is_markdown_with_the_state_beside_it(tmp_path):
    result = run("hetic-2026")
    pipeline.apply_decisions(
        result["state"],
        [(row["row_id"], "confirm", "") for row in pipeline.pending_rows(result["state"])],
    )
    pipeline.sign_off_state(result["state"], "Faris")
    target = pipeline.export_audit(result["state"], tmp_path / "hetic" / "audit_report.md")
    text = target.read_text(encoding="utf-8")
    assert text.startswith("# Anxiety Fighter")
    assert "| HETIC 2026 Student Innovation Prize | PASS | 54.17 | 86.36 | True | 76.56 |" in text
    assert "**verified**" in text
    state = json.loads((target.with_name("state.json")).read_text(encoding="utf-8"))
    assert state["scores"]["hetic-2026"]["F_prog"] == 76.56
    assert state["checkpoint"]["locked"] is False


def test_export_refuses_to_write_while_locked(tmp_path):
    result = run("hetic-2026")
    target = tmp_path / "locked" / "audit_report.md"
    with pytest.raises(CheckpointLocked):
        pipeline.export_audit(result["state"], target)
    assert not target.exists()
    assert not target.with_name("state.json").exists()


def test_openbot_tools_use_the_core_verdicts_not_a_second_check(tmp_path, monkeypatch):
    """The bot surface had the same double-verify bug: 3 tools, real rows, no gate."""
    monkeypatch.setenv("ANXIETY_FIGHTER_RUNS_DIR", str(tmp_path))
    from openbot_adapter import tools as adapter

    record = fixture("hetic-2026")
    ingested = adapter.tool_ingest_rulebook(record["raw_text"], record["source_url"])
    assert "error" not in ingested
    run_id = ingested["run_id"]

    extracted = adapter.tool_extract_and_verify(run_id, force_fallback=True)
    assert "error" not in extracted, extracted
    assert extracted["requirements"] and extracted["hard_rules"]
    assert extracted["dropped"] == []

    profile = {
        "name": "Faris", "age": 20, "country": "Egypt",
        "entity_type": "unincorporated student team", "enrolled_student": True,
        "team_size": 2, "hours_available": 10.5, "monthly_budget": 0.0,
    }
    scored = adapter.tool_score_and_gate(run_id, profile)
    assert "error" not in scored, scored
    assert scored["verified_requirements"] == len(extracted["requirements"])
    # Every requirement is UNCLEAR at Tier 3, so every one of them stays pending. The hard
    # rules the deterministic exclusion checkers can decide are no longer pending: that is
    # the checkers' verdict reaching the score, not a missing row.
    total_rows = len(extracted["requirements"]) + len(extracted["hard_rules"])
    assert scored["pending_rows"] >= len(extracted["requirements"])
    assert scored["pending_rows"] < total_rows
    assert scored["checkpoint_locked"] is True
    for name in adapter.FORBIDDEN_TOOLS:
        assert not hasattr(adapter, name), name


# ------------------------------------------------------------------------- CLI
def test_demo_replay_cli_prints_the_required_table(capsys):
    code = pipeline.demo(runs_dir=RUNS / "cli")
    printed = capsys.readouterr().out
    assert code == 0
    assert "no pending rows" not in printed
    assert "hetic-2026" in printed and "76.56" in printed and "54.17" in printed
    assert "12/12 gated calls blocked by the checkpoint" in printed
    assert "RationaleTooShort guard (10-char rationale) -> rejected" in printed


def test_demo_replay_only_accepts_underscores_and_hyphens(capsys):
    assert pipeline.demo(runs_dir=RUNS / "cli", only="hetic_2026") == 0
    printed = capsys.readouterr().out
    assert "hetic-2026" in printed
    assert "eu-deeptech-seed" not in printed


# ------------------------------------------------------------------------- UI
def _panel(programme_id: str):
    """Open ui/app.py in Streamlit's own harness and run the pipeline for one fixture."""
    app_test = pytest.importorskip("streamlit.testing.v1").AppTest
    at = app_test.from_file(str(ROOT / "ui" / "app.py"), default_timeout=60)
    at.run()
    assert not at.exception, at.exception
    source = next(box for box in at.sidebar.selectbox if box.label == "Rulebook source")
    source.set_value(
        next(option for option in source.options if programme_id in option)
    ).run()
    next(button for button in at.sidebar.button if button.label == "Run pipeline").click().run()
    assert not at.exception, at.exception
    return at


def test_streamlit_panel_renders_the_same_numbers_as_the_demo():
    """Streamlit's own harness: run ui/app.py, pick hetic-2026, press Run pipeline."""
    at = _panel("hetic-2026")

    result = at.session_state["af_result"]
    assert result["scores"]["programme_id"] == "hetic-2026"
    assert result["scores"]["f_prog"] == 76.56

    rendered = "\n".join(element.value for element in at.markdown)
    for expected in ("PASS", "54.17", "86.36", "76.56", "75.5", "79.7"):
        assert expected in rendered, expected
    # the checkpoint shows real rows and the gated tabs stay locked
    assert "G-04" in rendered and "G-05" in rendered
    assert any("LOCKED - Action Plan" in tab.label for tab in at.tabs)
    assert any("LOCKED - Export" in tab.label for tab in at.tabs)


def test_streamlit_panel_signs_off_and_unlocks():
    """The same harness drives the checkpoint to sign-off and the tabs unlock."""
    at = _panel("eu-deeptech-seed")

    rows = pipeline.pending_rows(at.session_state["af_result"]["state"])
    assert len(rows) == len(at.radio), rows

    at.text_input(key="signer_name").set_value("Faris")
    at.checkbox(key="responsibility_checked").check()
    at.run()
    sign_off = next(button for button in at.button if button.label == "Unlock & Sign Off")
    sign_off.click().run()
    assert not at.exception, at.exception
    assert at.session_state["af_state"].checkpoint.locked is False
    rendered = "\n".join(element.value for element in at.markdown)
    assert "CHECKPOINT SIGNED" in rendered


# --------------------------------------------------------------------- audit fixes
PASTED_RULEBOOK = (
    "The North Sea Deep Tech Fund backs pre-seed teams. "
    "Applicants must be incorporated in an EU Member State and have a 12-month "
    "operating history. "
    "The deadline is 18 December 2026 17:00 Europe/Paris. "
    "Late submissions are not reviewed."
)


def pasted_record(raw_text: str = PASTED_RULEBOOK, **extra) -> dict:
    """A rulebook with NO stored extraction: the path a judge exercises live."""
    record = {
        "programme_id": "pasted-north-sea",
        "name": "North Sea Deep Tech Fund",
        "source_url": "https://example.org/north-sea",
        "raw_text": raw_text,
        "deadline_raw": "",
        "timezone": "Europe/Paris",
        "rubric_inputs": {"v_noncash": 70.0, "a_theme": 70.0,
                          "hours_required": 10.0, "u_odds": 40.0},
        "expected_worked_profile_overrides": {},
    }
    record.update(extra)
    return record


def test_pasted_rulebook_fails_the_gate_through_the_live_path():
    """D1: the exclusion checkers reach the verdict on a rulebook, not on a fixture."""
    record = pasted_record()
    assert pipeline.recorded_extraction(record) is None      # nothing pre-assessed
    result = pipeline.run_programme(
        pipeline.base_profile(record), record, force_fallback=True
    )
    scores = result["scores"]
    assert result["extraction_source"] == "tier-3-forced"
    assert scores["gate"] == "FAIL", scores
    assert scores["f_prog"] == 0.0
    assert scores["exclusions_adopted"] >= 1
    failed = [row for row in result["verified_hard_rules"] if row.satisfied is False]
    assert failed, result["verified_hard_rules"]
    assert any("EXCLUSION_CHECKER" in (row.unclear_reason or "") for row in failed)
    # and the row the human sees carries the checker's reason
    blocker = next(b for b in result["blockers"] if b["row_id"] == failed[0].id)
    assert blocker["status"] == "BLOCKED"


def test_force_fallback_toggle_changes_the_run():
    """D2: the two toggle states are genuinely different runs."""
    record = fixture("hetic-2026")
    profile = pipeline.base_profile(record)
    recorded = pipeline.run_programme(profile, record, force_fallback=False)
    forced = pipeline.run_programme(profile, record, force_fallback=True)
    assert recorded["extraction_source"] == "fixture-recorded"
    assert recorded["scores"]["c_gen"] == 54.17
    assert forced["extraction_source"] == "tier-3-forced"
    assert forced["tier_used"] == 3
    assert forced["degraded"] is True
    assert forced["scores"]["c_gen"] != recorded["scores"]["c_gen"]


def test_demo_replay_prints_both_tables_and_says_which_is_which(capsys):
    """D3: recorded and Tier-3 are both printed, labelled, and the gap is stated."""
    assert pipeline.demo(runs_dir=RUNS / "cli") == 0
    printed = capsys.readouterr().out
    assert "RECORDED EXTRACTION" in printed and "THE PUBLISHED NUMBERS COME FROM HERE" in printed
    assert "TIER-3 DETERMINISTIC PARSER" in printed
    assert "54.17" in printed and "76.56" in printed          # the published numbers
    assert "DOES NOT reproduce" in printed                    # the gap is not hidden


def test_pasted_rulebook_deadline_sentence_is_used():
    """D4: no deadline field, but the text states one -> it is parsed, not guessed at."""
    record = pasted_record()
    assert record["deadline_raw"] == ""
    result = pipeline.run_programme(
        pipeline.base_profile(record), record, force_fallback=True
    )
    assert result["deadline"]["source"] == "text"
    assert result["deadline"]["status"] == "OK"
    assert result["deadline"]["hours_left"] > 0.0
    assert result["deadline"]["utc"] is not None


def test_action_plan_forecast_resolves_blockers():
    """D5: resolve_blockers is called with the ids it declares, so the line renders."""
    result = run("hetic-2026")
    state = result["state"]
    for row in pipeline.pending_rows(state):
        pipeline.apply_decisions(state, [(row["row_id"], "confirm", "")])
    pipeline.sign_off_state(state, "Faris")
    forecast = pipeline.forecast_for(state, result)
    assert forecast["resolved"] is not None
    assert forecast["resolved_ids"], forecast
    assert not [w for w in forecast["warnings"] if "resolve_blockers" in w]
    scenarios = forecast["scenarios"]
    assert {"now", "blockers_resolved", "best_case"} <= set(scenarios)


def test_scenario_cards_only_render_scores():
    """D6: the blockers list is not an F_prog card."""
    pytest.importorskip("streamlit")
    import importlib.util

    spec = importlib.util.spec_from_file_location("af_ui_app", ROOT / "ui" / "app.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    pairs = module._scenario_pairs(
        {"now": 1.0, "blockers_resolved": 2.0, "best_case": 3.0,
         "blockers": ["G-02", "G-03"]}
    )
    assert [name for name, _ in pairs] == ["now", "blockers resolved", "best case"]
    assert all(isinstance(value, float) for _, value in pairs)


def test_hand_edited_state_json_is_relocked_on_resume():
    """D8: a forged state.json cannot keep the checkpoint unlocked."""
    result = run("hetic-2026")
    forged = json.loads(result["state"].to_json())
    forged["checkpoint"] = {
        "locked": False,
        "decisions": {},
        "signed_off_by": "A Judge",
        "signed_off_at": "2026-12-18T12:00:00+00:00",
        "responsibility_checked": False,
    }
    state = pipeline.core("SessionState").from_json(json.dumps(forged))
    problems = pipeline.verify_signoff_state(state)
    assert problems, "the forged sign-off was believed"
    assert state.checkpoint.locked is True
    assert state.checkpoint.signed_off_by is None


def test_a_real_sign_off_survives_resume():
    """D8, the other direction: a state signed the real way stays unlocked."""
    result = run("hetic-2026")
    state = result["state"]
    for row in pipeline.pending_rows(state):
        pipeline.apply_decisions(state, [(row["row_id"], "confirm", "")])
    pipeline.sign_off_state(state, "Faris")
    resumed = pipeline.core("SessionState").from_json(state.to_json())
    assert pipeline.verify_signoff_state(resumed) == []
    assert resumed.checkpoint.locked is False


def test_openbot_namespace_carries_no_signing_machinery():
    """D7: no module attribute hands out the checkpoint, the audit or the export."""
    from openbot_adapter import tools as adapter

    assert not hasattr(adapter, "pipeline")
    for name in ("apply_decisions", "sign_off_state", "export_audit", "drill_for",
                 "render_audit_markdown", "sign_off", "record_decision"):
        assert not hasattr(adapter, name), name
    with pytest.raises(Exception):
        adapter._core("sign_off")
