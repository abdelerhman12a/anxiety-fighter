"""Two reliability holes, each with the test that would have caught it.

HOLE 1: a gate over zero extracted hard rules used to read PASS, so a rulebook the
        parser could not read (Arabic, badly formatted) came back green on nothing.
HOLE 2: a hard rule the extractor marked satisfied was never re-checked, so a
        deadline that had passed stayed satisfied forever.

Every fixture has hard rules, so neither fix may move a published number: that is
asserted here too, next to the fixes, in the same file.
"""
from __future__ import annotations

import json
import pathlib
import sys
from datetime import datetime, timedelta, timezone

import pytest

ROOT = pathlib.Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

import demo_replay as pipeline  # noqa: E402
from agent_core import scoring  # noqa: E402
from agent_core.deadlines import parse_deadline  # noqa: E402
from agent_core.models import Evidence, Gate, HardRule, Programme, Requirement  # noqa: E402

RUNS = ROOT / "runs" / "test"

ARABIC_RULEBOOK = (
    "برنامج دعم الشركات الناشئة في مجال التكنولوجيا العميقة. "
    "يجب أن تكون الشركة مسجلة في دولة عضو في الاتحاد الأوروبي. "
    "يجب أن يكون المتقدمون طلابًا مسجلين. "
    "الموعد النهائي للتقديم هو 18 ديسمبر 2026 الساعة 17:00 بتوقيت باريس."
)


def fixture(programme_id: str) -> dict:
    for record in pipeline.load_fixtures():
        if record["programme_id"] == programme_id:
            return record
    raise AssertionError(f"no fixture {programme_id}")


def unreadable_record(raw_text: str = ARABIC_RULEBOOK) -> dict:
    """A rulebook with no stored extraction: the path a judge exercises live."""
    return {
        "programme_id": "arabic-rulebook",
        "name": "Arabic rulebook",
        "source_url": "https://example.org/ar",
        "raw_text": raw_text,
        "deadline_raw": "",
        "timezone": "Europe/Paris",
        "rubric_inputs": {"v_noncash": 85.0, "a_theme": 85.0,
                          "hours_required": 10.0, "u_odds": 60.0},
        "expected_worked_profile_overrides": {},
    }


# --------------------------------------------------------------------- HOLE 1
def test_rulebook_with_no_extractable_rules_is_not_a_pass():
    """The reported reproduction: Arabic rulebook -> 0 rules -> gate PASS."""
    record = unreadable_record()
    result = pipeline.run_programme(
        pipeline.base_profile(record), record, force_fallback=True, runs_dir=RUNS
    )
    scores = result["scores"]
    assert scores["verified_hard_rules"] == 0, scores
    assert scores["verified_requirements"] == 0, scores
    assert scores["gate"] != "PASS"
    assert scores["gate"] == "NOT_ASSESSED"
    assert scores["assessed"] is False
    assert "no eligibility rules could be extracted" in scores["gate_reason"]
    assert "not an assessment" in scores["gate_reason"]


def test_gate_over_zero_hard_rules_is_not_assessed_in_the_core():
    """Core level, no fixture: no hard rules at all is never PASS."""
    gate, rows = scoring.eligibility_gate([])
    assert gate is Gate.NOT_ASSESSED
    assert rows == []

    programme = Programme(
        programme_id="no-rules", name="No rules",
        raw_text="Some text with no eligibility sentence in it.",
        requirements=[Requirement(id="Q-1", text="describe the idea", quote_id="R-01",
                                  kind="general", weight=2, evidence=Evidence.VERIFIED)],
        hard_rules=[],
    )
    report = scoring.evaluate(pipeline.base_profile({}), programme)
    assert report["E"] == "NOT_ASSESSED"
    assert report["assessed"] is False
    assert "not an assessment" in report["gate_reason"]
    # and it is not scored as if it had passed: the conditional factor applies
    weighted = (scoring.W_C_GEN * report["C_gen"] + scoring.W_C_LEG * report["C_leg"]
                + scoring.W_V_NONCASH * report["rubric_inputs"].get("v_noncash", 0.0)
                + scoring.W_A_THEME * report["rubric_inputs"].get("a_theme", 0.0)
                + scoring.W_T_FEAS * report["T_feas"]
                + scoring.W_U_ODDS * report["rubric_inputs"].get("u_odds", 0.0))
    assert report["F_prog"] == pytest.approx(weighted * scoring.CONDITIONAL_FACTOR, abs=0.02)


def test_empty_rulebook_says_nothing_was_available():
    record = unreadable_record(raw_text="")
    result = pipeline.run_programme(
        pipeline.base_profile(record), record, force_fallback=True, runs_dir=RUNS
    )
    scores = result["scores"]
    assert scores["gate"] == "NOT_ASSESSED"
    assert "no rulebook text" in scores["gate_reason"]


def test_every_fixture_still_passes_or_fails_on_real_rules():
    """The fix must not turn a real assessment into NOT_ASSESSED."""
    for record in pipeline.load_fixtures():
        result = pipeline.run_programme(
            pipeline.base_profile(record), record, runs_dir=RUNS
        )
        scores = result["scores"]
        assert scores["gate"] != "NOT_ASSESSED", record["programme_id"]
        assert scores["assessed"] is True, record["programme_id"]
        assert scores["verified_hard_rules"] > 0, record["programme_id"]


# --------------------------------------------------------------------- HOLE 2
def test_hetic_deadline_moved_into_the_past_fails_the_gate():
    """The reported reproduction: HETIC with its deadline in 2020 still read PASS."""
    record = dict(fixture("hetic-2026"))
    record["deadline_raw"] = "01 January 2020 17:00 Europe/Paris"
    result = pipeline.run_programme(pipeline.base_profile(record), record, runs_dir=RUNS)
    scores = result["scores"]
    assert scores["gate"] == "FAIL", scores
    assert scores["f_prog"] == 0.0
    assert scores["failing_hard_rules"], scores
    assert "H-03" in scores["failing_hard_rules"]
    row = next(r for r in result["verified_hard_rules"] if r.id == "H-03")
    assert row.satisfied is False
    assert row.unclear_reason == "DEADLINE_PASSED"


def test_live_path_past_deadline_fails_without_any_as_of():
    """Wall clock, no fixture as-of: the deadline is re-read at scoring time."""
    record = dict(fixture("hetic-2026"))
    record.pop("expected_as_of_utc", None)
    record["deadline_raw"] = "01 January 2020 17:00 Europe/Paris"
    result = pipeline.run_programme(pipeline.base_profile(record), record, runs_dir=RUNS)
    assert result["scores"]["gate"] == "FAIL"
    assert result["scores"]["hours_left"] == 0.0


def test_a_satisfied_deadline_row_is_re_adopted_from_the_checker():
    """Core-level: an extractor 'satisfied: true' on a passed deadline must not survive."""
    snapshot = pipeline.core("RuleSnapshot")(
        programme_id="p", name="p", source_url="", fetched_at_utc=datetime.now(timezone.utc),
        raw_text="Applications must be submitted before the deadline.",
        redacted_text="", pii_redactions=0,
        chunks=[pipeline.core("RuleChunk")(
            id="R-01", text="Applications must be submitted before the deadline.",
            char_start=0, char_end=52)],
    )
    payload = {
        "requirements": [],
        "hard_rules": [{
            "id": "H-01",
            "text": "Applications must be submitted before the deadline.",
            "quote_id": "R-01",
            "verbatim_quote": "Applications must be submitted before the deadline",
            "satisfied": True,
            "unclear_reason": "",
        }],
    }
    extraction = pipeline.core("build_extraction")(snapshot, payload)
    programme = Programme(
        programme_id="p", name="p",
        raw_text="Applications must be submitted before the deadline.",
        deadline_utc=datetime.now(timezone.utc) - timedelta(days=3),
        hard_rules=extraction.hard_rules,
    )
    scored = pipeline.score_from_extraction(
        pipeline.base_profile({}), programme, snapshot, extraction,
        {"v_noncash": 50.0, "a_theme": 50.0, "hours_required": 1.0, "u_odds": 50.0},
        [], now_utc=datetime.now(timezone.utc),
    )
    assert scored["gate"] == "FAIL", scored["scores"]
    assert scored["hard_rules"][0].satisfied is False
    assert scored["hard_rules"][0].unclear_reason == "DEADLINE_PASSED"
    assert scored["exclusions_adopted"][0]["overrode_extraction"] is True


def test_checker_overrides_a_satisfied_row_only_when_it_can_decide():
    """A decided verdict wins; an undecidable one (NO_CHECKER) leaves the row alone."""
    profile = pipeline.base_profile({"country": "Egypt", "entity_type": "unincorporated"})
    satisfied = HardRule(id="H-1", text="Applicants must be incorporated in an EU Member State.",
                         quote_id="R-01", satisfied=True)
    undecidable = HardRule(id="H-2", text="The jury may invite shortlisted teams to a pitch.",
                           quote_id="R-02", satisfied=None,
                           unclear_reason="UNASSESSED_BY_EXTRACTOR")
    programme = Programme(programme_id="p", name="p", raw_text="x",
                          hard_rules=[satisfied, undecidable])
    snapshot = pipeline.core("RuleSnapshot")(
        programme_id="p", name="p", source_url="", fetched_at_utc=datetime.now(timezone.utc),
        raw_text="x", redacted_text="", pii_redactions=0, chunks=[])
    scored = pipeline.score_from_extraction(
        profile, programme, snapshot,
        {"requirements": [], "hard_rules": [satisfied, undecidable]},
        {"v_noncash": 50.0, "a_theme": 50.0, "hours_required": 1.0, "u_odds": 50.0},
        [], skip_verify=True, now_utc=datetime.now(timezone.utc),
    )
    rows = {r.id: r for r in scored["hard_rules"]}
    assert rows["H-1"].satisfied is False          # the checker decided, and it wins
    assert rows["H-2"].satisfied is None           # nothing could decide it
    assert scored["gate"] == "FAIL"


# ------------------------------------------------------- published numbers hold
def test_published_numbers_are_unchanged_by_both_fixes():
    expected = {
        "hetic-2026": ("PASS", 54.17, 86.36, 76.56),
        "eu-deeptech-seed": ("FAIL", 45.00, 36.11, 0.00),
        "mena-youth-climate": ("CONDITIONAL", 25.00, 50.00, 40.07),
        "global-student-hackathon-stale": ("FAIL", 100.00, 50.00, 0.00),
    }
    for programme_id, (gate, c_gen, c_leg, f_prog) in expected.items():
        record = fixture(programme_id)
        result = pipeline.run_programme(
            pipeline.base_profile(record), record, runs_dir=RUNS
        )
        scores = result["scores"]
        assert (scores["gate"], scores["c_gen"], scores["c_leg"],
                scores["f_prog"]) == (gate, c_gen, c_leg, f_prog), programme_id
        assert scores["gate_reason"] == "" or gate in ("FAIL", "CONDITIONAL")
