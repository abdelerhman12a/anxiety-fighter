"""Full suite for the Anxiety Fighter deterministic core.

The worked-example numbers in section 2 of the dossier are a hard gate:
HETIC must give E=PASS, C_gen=54.17, C_leg=86.36, B_leg=True, F_prog=76.56;
EU DeepTech must give E=FAIL and F_prog=0.0 off rule [R-04].
"""
from __future__ import annotations

import json
import pathlib
from datetime import datetime, timedelta, timezone

import pytest

from agent_core import audit, checkpoint, deadlines, drill, exclusions, extract, forecast
from agent_core import ingest, models, scoring, verify
from agent_core.models import (AuditRecord, CheckpointLocked, CheckpointState, Decision,
                               Evidence, FounderProfile, Gate, HardRule, MissingCitation,
                               Programme, RationaleTooShort, Requirement, RuleChunk,
                               RuleSnapshot, SessionState)

FIXTURES = pathlib.Path(__file__).resolve().parent.parent / "data" / "sample_programmes"
FIXTURE_FILES = ["hetic_2026.json", "eu_deeptech_seed.json",
                 "mena_youth_climate_grant.json", "global_student_hackathon_stale.json"]


# --------------------------------------------------------------------------- helpers
def load_fixture(name: str):
    payload = json.loads((FIXTURES / name).read_text(encoding="utf-8"))
    profile = FounderProfile(**payload["expected_worked_profile_overrides"])
    parsed = deadlines.parse_deadline(payload["deadline_raw"],
                                      tz_guess=payload["timezone"])
    programme = Programme(
        programme_id=payload["programme_id"], name=payload["name"],
        source_url=payload["source_url"], deadline_raw=payload["deadline_raw"],
        deadline_utc=parsed.deadline_utc, timezone=payload["timezone"],
        raw_text=payload["raw_text"],
        hard_rules=[HardRule.from_dict(h)
                    for h in payload["expected_extraction"]["hard_rules"]],
        requirements=[Requirement.from_dict(r)
                      for r in payload["expected_extraction"]["requirements"]],
        rubric_inputs=payload["rubric_inputs"],
    )
    as_of = datetime.fromisoformat(payload["expected_as_of_utc"])
    return payload, profile, programme, as_of


def make_state(programme=None, profile=None) -> SessionState:
    profile = profile or FounderProfile("Faris", 20, "Egypt", "unincorporated",
                                        True, 2, 10.5)
    programmes = [programme] if programme else []
    return SessionState(run_id="run-test", profile=profile, programmes=programmes,
                        scores={}, checkpoint=CheckpointState(), audit=[],
                        fallback_tier=3)


def sign_off_state(state: SessionState) -> SessionState:
    for row in checkpoint.pending_items(state):
        checkpoint.record_decision(state.checkpoint, row, "confirm", "")
    checkpoint.sign_off(state.checkpoint, "Faris", checkpoint.pending_items(state))
    return state


# --------------------------------------------------------------------------- models
def test_evidence_values_are_the_documented_multipliers():
    assert Evidence.VERIFIED.value == 1.0
    assert Evidence.PARTIAL.value == 0.5
    assert Evidence.UNCLEAR.value == 0.25
    assert Evidence.MISSING.value == 0.0


def test_gate_values():
    assert [g.value for g in Gate] == ["PASS", "FAIL", "CONDITIONAL", "NOT_ASSESSED"]


def test_requirement_raises_missing_citation_on_empty_quote():
    with pytest.raises(MissingCitation):
        Requirement("G-1", "text", "", "general", 1, Evidence.VERIFIED)


def test_requirement_raises_missing_citation_on_unknown_quote():
    with pytest.raises(MissingCitation):
        Requirement("G-1", "text", "UNKNOWN", "general", 1, Evidence.VERIFIED)


def test_requirement_rejects_bad_kind_and_weight():
    with pytest.raises(ValueError):
        Requirement("G-1", "text", "R-01", "nonsense", 1, Evidence.VERIFIED)
    with pytest.raises(ValueError):
        Requirement("G-1", "text", "R-01", "general", 7, Evidence.VERIFIED)


def test_hard_rule_requires_reason_when_unclear():
    with pytest.raises(ValueError):
        HardRule("H-1", "text", "R-01", None)
    assert HardRule("H-1", "text", "R-01", None, "NO_CHECKER").satisfied is None


def test_founder_profile_clamps_negative_hours():
    profile = FounderProfile("A", 20, "Egypt", "none", True, 1, -4.0)
    assert profile.hours_available == 0.0


def test_programme_allows_none_deadline():
    programme = Programme("p", "P", deadline_utc=None)
    assert programme.deadline_utc is None


def test_session_state_json_round_trip_is_byte_identical():
    payload, profile, programme, _ = load_fixture("hetic_2026.json")
    state = make_state(programme, profile)
    state.scores = {"hetic-2026": scoring.evaluate(profile, programme)}
    checkpoint.record_decision(state.checkpoint, "G-04", "override",
                               "Waitlist export is in the shared drive, verified today.")
    first = state.to_json()
    second = SessionState.from_json(first).to_json()
    assert first == second


def test_session_state_round_trip_preserves_values():
    payload, profile, programme, _ = load_fixture("hetic_2026.json")
    state = make_state(programme, profile)
    restored = SessionState.from_json(state.to_json())
    assert restored.run_id == state.run_id
    assert restored.profile.hours_available == 10.5
    assert restored.programmes[0].requirements[0].evidence is Evidence.VERIFIED
    assert restored.checkpoint.locked is True
    assert restored.fallback_tier == 3


# --------------------------------------------------------------------------- ingest
def test_split_sentences_keeps_abbreviations_intact():
    text = "Applicants must be incorporated, e.g. in France. No. 10 applies here."
    assert ingest.split_sentences(text) == [
        "Applicants must be incorporated, e.g. in France.",
        "No. 10 applies here.",
    ]


def test_split_sentences_keeps_numbered_clauses_intact():
    text = "See clause 1.4. which binds the team. Then sign it."
    parts = ingest.split_sentences(text)
    assert parts[0] == "See clause 1.4. which binds the team."
    assert parts[1] == "Then sign it."


def test_index_rules_ids_and_offsets_are_real():
    text = "First rule here. Second rule here. Third rule here."
    chunks = ingest.index_rules(text)
    assert [c.id for c in chunks] == ["R-01", "R-02", "R-03"]
    for chunk in chunks:
        assert text[chunk.char_start:chunk.char_end] == chunk.text


def test_index_rules_widens_to_three_digits_past_99():
    text = " ".join(f"Rule number {i} applies." for i in range(1, 101))
    chunks = ingest.index_rules(text)
    assert len(chunks) == 100
    assert chunks[0].id == "R-001"
    assert chunks[-1].id == "R-100"
    assert sorted(c.id for c in chunks) == [c.id for c in chunks]


def test_redact_pii_replaces_emails_and_egyptian_mobiles():
    text = ("Write to faris@hetic.fr or call +20 101 234 5678, 01012345678, "
            "00201012345678 or +201091856006.")
    redacted, count = ingest.redact_pii(text)
    assert "[EMAIL]" in redacted
    assert "faris@hetic.fr" not in redacted
    assert count == 5
    assert redacted.count("[PHONE]") == 4


def test_redact_pii_leaves_dates_and_amounts_alone():
    text = "Deadline 2026-12-18 17:00 Europe/Paris, fee 500 EUR, ref 1234567890."
    redacted, count = ingest.redact_pii(text)
    assert redacted == text
    assert count == 0


def test_snapshot_stamps_utc_and_indexes_chunks():
    snap = ingest.snapshot("One rule. Two rules.", "https://example.org",
                           programme_id="p1", name="P1")
    assert snap.fetched_at_utc.tzinfo is not None
    assert snap.fetched_at_utc.utcoffset() == timedelta(0)
    assert [c.id for c in snap.chunks] == ["R-01", "R-02"]
    assert snap.chunk_map()["R-01"] == "One rule."


# --------------------------------------------------------------------------- verify
def test_threshold_is_exactly_060():
    assert verify.THRESHOLD == 0.60


def test_overlap_ratio_normalises_case_and_whitespace():
    source = "Applicants  must be   incorporated legal entities"
    assert verify.overlap_ratio("applicants must be incorporated legal entities", source) == 1.0


def test_verify_long_rule_short_clause_passes_via_verbatim_substring():
    long_rule = ("Applicants must be incorporated legal entities registered in an EU "
                 "Member State or Horizon Europe associated country with a minimum "
                 "12-month operating history.")
    source_map = {"R-04": long_rule}
    item = {"quote_id": "R-04", "verbatim_quote": "registered in an EU Member State"}
    result = verify.verify_item(item, source_map)
    assert result.verified is True
    assert result.ratio < verify.THRESHOLD
    assert result.reason == "VERBATIM_SUBSTRING"


def test_verify_drops_low_overlap_hallucination():
    source_map = {"R-04": "Applicants must be incorporated legal entities."}
    item = {"quote_id": "R-04", "verbatim_quote": "a fleet of autonomous drones"}
    result = verify.verify_item(item, source_map)
    assert result.verified is False
    assert result.reason == "LOW_OVERLAP"


def test_verify_drops_unknown_and_missing_quote_ids():
    source_map = {"R-04": "Applicants must be incorporated legal entities."}
    assert verify.verify_item({"quote_id": "UNKNOWN",
                               "verbatim_quote": "incorporated"}, source_map).reason == "NO_QUOTE"
    assert verify.verify_item({"quote_id": "",
                               "verbatim_quote": "incorporated"}, source_map).reason == "NO_QUOTE"


def test_verify_drops_wrong_chunk_id_even_with_perfect_text():
    source_map = {"R-04": "Applicants must be incorporated legal entities."}
    item = {"quote_id": "R-09",
            "verbatim_quote": "Applicants must be incorporated legal entities."}
    assert verify.verify_item(item, source_map).reason == "NO_QUOTE"


def test_verify_short_substring_under_15_chars_needs_overlap():
    source_map = {"R-04": "Applicants must be incorporated legal entities registered now."}
    item = {"quote_id": "R-04", "verbatim_quote": "registered"}
    result = verify.verify_item(item, source_map)
    assert result.verified is False


def test_verify_all_preserves_order_and_splits():
    source_map = {"R-01": "Teams must submit a prototype.", "R-02": "Teams must be enrolled."}
    items = [
        {"id": "a", "quote_id": "R-01", "verbatim_quote": "Teams must submit a prototype."},
        {"id": "b", "quote_id": "R-02", "verbatim_quote": "a fleet of drones"},
        {"id": "c", "quote_id": "R-02", "verbatim_quote": "Teams must be enrolled."},
    ]
    verified, dropped = verify.verify_all(items, source_map)
    assert [v.id for v in verified] == ["a", "c"]
    assert [d.id for d in dropped] == ["b"]


# --------------------------------------------------------------------------- extract
def test_build_prompt_truncates_at_60_chunks():
    chunks = [RuleChunk(f"R-{i:03d}", f"rule {i}", i, i + 1) for i in range(80)]
    prompt, truncated = extract.build_prompt(chunks)
    assert truncated is True
    assert "[R-059]" in prompt
    assert "[R-060]" not in prompt


def test_build_prompt_does_not_flag_60_chunks():
    chunks = [RuleChunk(f"R-{i:02d}", f"rule {i}", i, i + 1) for i in range(60)]
    _, truncated = extract.build_prompt(chunks)
    assert truncated is False


def test_call_llm_force_fallback_returns_tier_3_without_network():
    payload, tier = extract.call_llm("anything", tier=1, force_fallback=True)
    assert payload == {}
    assert tier == 3


def test_call_llm_never_raises_when_no_keys(monkeypatch):
    for key in ("GEMINI_API_KEY", "GROQ_API_KEY", "OLLAMA_BASE_URL"):
        monkeypatch.delenv(key, raising=False)
    payload, tier = extract.call_llm("anything")
    assert payload == {}
    assert tier == 3


def test_call_llm_cascades_on_http_error(monkeypatch):
    monkeypatch.setenv("GEMINI_API_KEY", "not-a-real-key")
    monkeypatch.delenv("GROQ_API_KEY", raising=False)
    monkeypatch.delenv("OLLAMA_BASE_URL", raising=False)

    def boom(*args, **kwargs):
        raise OSError("simulated 429 / timeout")

    monkeypatch.setattr(extract, "_http_json", boom)
    payload, tier = extract.call_llm("anything")
    assert tier == 3


def test_deterministic_parse_is_empty_safe():
    parsed = extract.deterministic_parse([])
    assert parsed["requirements"] == []
    assert parsed["hard_rules"] == []
    assert parsed["source"] == "regex"


def test_deterministic_parse_tags_source_and_finds_rules():
    chunks = ingest.index_rules(
        "Applicants must be incorporated in France. Teams should submit a prototype. "
        "All data must follow GDPR rules.")
    parsed = extract.deterministic_parse(chunks)
    assert parsed["source"] == "regex"
    assert len(parsed["requirements"]) >= 3
    assert parsed["hard_rules"]
    assert all(r["quote_id"].startswith("R-") for r in parsed["requirements"])
    assert parsed["hard_rules"][0]["unclear_reason"] == "TIER3_UNASSESSED"


def test_extraction_schema_is_strict():
    assert extract.EXTRACTION_SCHEMA["additionalProperties"] is False
    assert extract.EXTRACTION_SCHEMA["required"] == ["requirements", "hard_rules"]
    quote = extract.EXTRACTION_SCHEMA["properties"]["requirements"]["items"][
        "properties"]["quote_id"]
    assert "UNKNOWN" in quote["description"]


def test_extract_rules_degrades_to_tier_3(monkeypatch):
    for key in ("GEMINI_API_KEY", "GROQ_API_KEY", "OLLAMA_BASE_URL"):
        monkeypatch.delenv(key, raising=False)
    snap = ingest.snapshot(
        "Applicants must be incorporated legal entities. Teams should submit a prototype.",
        "https://example.org")
    result = extract.extract_rules(snap)
    assert result.tier_used == 3
    assert result.degraded is True
    assert result.requirements
    assert result.dropped == []


def test_extract_rules_drops_unverifiable_items(monkeypatch):
    for key in ("GEMINI_API_KEY", "GROQ_API_KEY", "OLLAMA_BASE_URL"):
        monkeypatch.delenv(key, raising=False)
    snap = ingest.snapshot("Applicants must be incorporated legal entities.", "https://x")
    fake = {"requirements": [
        {"id": "Q-1", "text": "Fabricated", "quote_id": "UNKNOWN",
         "verbatim_quote": "a fleet of drones", "kind": "general", "weight": 1,
         "evidence": "VERIFIED"}],
        "hard_rules": []}
    monkeypatch.setattr(extract, "call_llm", lambda *a, **k: (fake, 1))
    result = extract.extract_rules(snap)
    assert all(r.text != "Fabricated" for r in result.requirements)
    assert result.tier_used == 3          # fell through to the parser
    assert any(d.reason == "NO_QUOTE" for d in result.dropped)


# --------------------------------------------------------------------------- deadlines
def test_parse_deadline_ok_with_named_zone():
    result = deadlines.parse_deadline("18 December 2026 17:00 Europe/Paris")
    assert result.status == deadlines.OK
    assert result.timezone_name == "Europe/Paris"
    assert result.deadline_utc == datetime(2026, 12, 18, 16, 0, tzinfo=timezone.utc)


def test_parse_deadline_without_timezone_is_ambiguous():
    result = deadlines.parse_deadline("2026-12-18 17:00")
    assert result.status == deadlines.AMBIGUOUS_TIMEZONE
    assert result.deadline_utc is None


def test_parse_deadline_without_year_is_ambiguous():
    result = deadlines.parse_deadline("18 December 17:00 Europe/Paris")
    assert result.status == deadlines.AMBIGUOUS_YEAR
    assert result.deadline_utc is None


def test_parse_deadline_accepts_tz_guess():
    result = deadlines.parse_deadline("2026-12-18 17:00", tz_guess="Europe/Paris")
    assert result.status == deadlines.OK


def test_to_local_converts_paris_to_cairo():
    utc = datetime(2026, 12, 18, 16, 0, tzinfo=timezone.utc)
    assert deadlines.to_local(utc, "Africa/Cairo").strftime("%Y-%m-%d %H:%M %z") \
        == "2026-12-18 18:00 +0200"
    assert deadlines.to_local(utc, "Europe/Paris").strftime("%H:%M %z") == "17:00 +0100"


def test_to_local_is_dst_accurate_across_paris_spring_forward():
    before = deadlines.to_local(datetime(2027, 3, 28, 0, 30, tzinfo=timezone.utc),
                                "Europe/Paris")
    after = deadlines.to_local(datetime(2027, 3, 28, 1, 30, tzinfo=timezone.utc),
                               "Europe/Paris")
    assert before.utcoffset() == timedelta(hours=1)
    assert after.utcoffset() == timedelta(hours=2)
    assert before.strftime("%H:%M") == "01:30"
    assert after.strftime("%H:%M") == "03:30"


def test_hours_remaining_floored_at_zero():
    past = datetime(2026, 1, 1, tzinfo=timezone.utc)
    now = datetime(2026, 1, 2, tzinfo=timezone.utc)
    assert deadlines.hours_remaining(past, now) == 0.0
    assert deadlines.hours_remaining(None, now) == 0.0
    future = datetime(2026, 1, 1, 5, tzinfo=timezone.utc)
    assert deadlines.hours_remaining(future, now) == 0.0
    later = datetime(2026, 1, 2, 3, tzinfo=timezone.utc)
    assert deadlines.hours_remaining(later, now) == 3.0


def test_staleness_exactly_seven_days_returns_none():
    now = datetime(2026, 12, 18, 12, tzinfo=timezone.utc)
    snap = RuleSnapshot("p", "n", "u", now - timedelta(days=7), "", "", 0, [])
    assert deadlines.staleness(snap, now) is None


def test_staleness_eight_days_warns_with_exact_string():
    now = datetime(2026, 12, 18, 12, tzinfo=timezone.utc)
    snap = RuleSnapshot("p", "n", "u", now - timedelta(days=8), "", "", 0, [])
    assert deadlines.staleness(snap, now) == (
        "STALE DATA WARNING: rule snapshot is >7 days old — "
        "verify official deadline before acting.")


# --------------------------------------------------------------------------- scoring
def test_eligibility_gate_precedence():
    ok = HardRule("H-1", "t", "R-01", True)
    bad = HardRule("H-2", "t", "R-02", False)
    unclear = HardRule("H-3", "t", "R-03", None, "NO_CHECKER")
    assert scoring.eligibility_gate([ok])[0] is Gate.PASS
    assert scoring.eligibility_gate([ok, unclear])[0] is Gate.CONDITIONAL
    assert scoring.eligibility_gate([ok, unclear, bad])[0] is Gate.FAIL
    assert scoring.eligibility_gate([ok, unclear, bad])[1] == [bad]


def test_eligibility_gate_empty_is_not_assessed():
    """A gate over zero hard rules is NOT_ASSESSED, never PASS.

    This test used to assert PASS. That was the reliability hole: a rulebook the parser
    could not read yields no hard rules, and PASS on nothing is the worst answer this
    tool can give. See tests/test_reliability.py for the end-to-end proof.
    """
    gate, rows = scoring.eligibility_gate([])
    assert gate is Gate.NOT_ASSESSED
    assert rows == []


def test_compliance_general_empty_is_zero_and_true():
    assert scoring.compliance_general([]) == (0.0, True)


def test_compliance_general_weighted_percent():
    reqs = [Requirement("a", "t", "R-01", "general", 3, Evidence.VERIFIED),
            Requirement("b", "t", "R-02", "general", 1, Evidence.MISSING)]
    pct, no_blocker = scoring.compliance_general(reqs)
    assert round(pct, 2) == 75.0
    assert no_blocker is True


def test_compliance_legal_sets_b_leg_on_weight_three_gap():
    reqs = [Requirement("a", "t", "R-01", "legal", 3, Evidence.VERIFIED),
            Requirement("b", "t", "R-02", "legal", 3, Evidence.PARTIAL)]
    pct, b_leg = scoring.compliance_legal(reqs)
    assert round(pct, 2) == 75.0
    assert b_leg is True


def test_compliance_legal_b_leg_false_when_weight_three_verified():
    reqs = [Requirement("a", "t", "R-01", "legal", 3, Evidence.VERIFIED),
            Requirement("b", "t", "R-02", "legal", 1, Evidence.MISSING)]
    assert scoring.compliance_legal(reqs)[1] is False


def test_time_feasibility():
    assert scoring.time_feasibility(10.5, 0) == 100.0
    assert scoring.time_feasibility(10.5, 21.0) == 50.0
    assert scoring.time_feasibility(30.0, 10.0) == 100.0
    assert scoring.time_feasibility(0.0, 10.0) == 0.0


def test_programme_fit_fail_returns_zero_immediately():
    assert scoring.programme_fit(Gate.FAIL, 100, 100, 100, 100, 100, 100) == 0.0


def test_programme_fit_conditional_applies_07_factor():
    pass_score = scoring.programme_fit(Gate.PASS, 50, 50, 50, 50, 50, 50)
    cond_score = scoring.programme_fit(Gate.CONDITIONAL, 50, 50, 50, 50, 50, 50)
    assert pass_score == 50.0
    assert cond_score == 35.0


def test_programme_fit_uses_the_published_weights():
    assert scoring.programme_fit(Gate.PASS, 100, 0, 0, 0, 0, 0) == 25.0
    assert scoring.programme_fit(Gate.PASS, 0, 100, 0, 0, 0, 0) == 20.0
    assert scoring.programme_fit(Gate.PASS, 0, 0, 100, 0, 0, 0) == 20.0
    assert scoring.programme_fit(Gate.PASS, 0, 0, 0, 100, 0, 0) == 15.0
    assert scoring.programme_fit(Gate.PASS, 0, 0, 0, 0, 100, 0) == 10.0
    assert scoring.programme_fit(Gate.PASS, 0, 0, 0, 0, 0, 100) == 10.0


def test_confidence_band_and_interpretation():
    # No hard rules -> the gate is NOT_ASSESSED, so both ends of the band carry the
    # conditional factor (0.7) exactly like F_prog does. The band used to read
    # (32.5, 57.5) when zero hard rules scored as PASS.
    reqs = [Requirement("a", "t", "R-01", "general", 3, Evidence.UNCLEAR)]
    low, high = scoring.confidence_band(reqs, [], gate=Gate.PASS,
                                        v_noncash=50, a_theme=50,
                                        t_feas=100, u_odds=50)
    assert (low, high) == (22.75, 40.25)
    assert scoring.band_interpretation(low, high) == "AMBIGUOUS: human must resolve the flagged rules"
    assert scoring.band_interpretation(70.0, 75.0) == "STABLE"


# --------------------------------------------------------------------------- worked example (hard gate)
def test_worked_example_hetic_exact_numbers():
    payload, profile, programme, _ = load_fixture("hetic_2026.json")
    result = scoring.evaluate(profile, programme)
    assert result["E"] == Gate.PASS.value
    assert abs(result["C_gen"] - 54.17) <= 0.01, result["C_gen"]
    assert abs(result["C_leg"] - 86.36) <= 0.01, result["C_leg"]
    assert result["B_leg"] is True
    assert abs(result["T_feas"] - 100.0) <= 0.01
    assert abs(result["F_prog"] - 76.56) <= 0.01, result["F_prog"]


def test_worked_example_hetic_band_is_stable():
    payload, profile, programme, _ = load_fixture("hetic_2026.json")
    result = scoring.evaluate(profile, programme)
    assert result["band"] == "STABLE"
    assert result["F_low"] <= result["F_prog"] <= result["F_high"]


def test_worked_example_eu_deeptech_fails_on_r04():
    payload, profile, programme, _ = load_fixture("eu_deeptech_seed.json")
    result = scoring.evaluate(profile, programme)
    assert result["E"] == Gate.FAIL.value
    assert result["F_prog"] == 0.0
    failing_quote = [r.quote_id for r in programme.hard_rules
                     if r.satisfied is False]
    assert "R-04" in failing_quote
    assert "R-04" in payload["expected_scores"]["failing_rule"]


def test_worked_example_eu_r04_is_the_incorporation_rule():
    payload, profile, programme, _ = load_fixture("eu_deeptech_seed.json")
    rule = next(h for h in programme.hard_rules if h.quote_id == "R-04")
    assert "incorporated legal entities registered in an EU Member State" in rule.text
    assert rule.satisfied is False


def test_worked_example_mena_is_conditional_and_ambiguous():
    payload, profile, programme, _ = load_fixture("mena_youth_climate_grant.json")
    result = scoring.evaluate(profile, programme)
    assert result["E"] == Gate.CONDITIONAL.value
    assert result["F_high"] - result["F_low"] > 15
    assert result["band"].startswith("AMBIGUOUS")
    ambiguous = [h for h in programme.hard_rules if h.satisfied is None]
    assert len(ambiguous) == payload["expected_scores"]["ambiguous_rule_count"]


def test_worked_example_mena_conditional_factor_is_applied():
    payload, profile, programme, _ = load_fixture("mena_youth_climate_grant.json")
    result = scoring.evaluate(profile, programme)
    unconditional = scoring.programme_fit(
        Gate.PASS, result["C_gen"], result["C_leg"],
        programme.rubric_inputs["v_noncash"], programme.rubric_inputs["a_theme"],
        result["T_feas"], programme.rubric_inputs["u_odds"])
    assert abs(result["F_prog"] - round(unconditional * 0.7, 2)) <= 0.01


def test_worked_example_stale_fixture_warns_and_fails():
    payload, profile, programme, as_of = load_fixture("global_student_hackathon_stale.json")
    snap = RuleSnapshot("p", "n", "u", datetime.fromisoformat(payload["fetched_at_utc"]),
                        "", "", 0, [])
    assert deadlines.staleness(snap, as_of) is not None
    result = scoring.evaluate(profile, programme)
    assert result["E"] == Gate.FAIL.value
    assert result["F_prog"] == 0.0
    assert deadlines.hours_remaining(programme.deadline_utc, as_of) == 0.0


# --------------------------------------------------------------------------- exclusions
def _faris():
    return FounderProfile("Faris", 20, "Egypt", "unincorporated", True, 2, 10.5)


def test_check_entity_unincorporated_fails_incorporation_rule():
    rule = HardRule("H", "Applicants must be incorporated legal entities.", "R-01", True)
    assert exclusions.check_entity(_faris(), rule).satisfied is False


def test_check_entity_negated_rule_passes_for_unincorporated():
    rule = HardRule("H", "Projects must not be incorporated companies.", "R-01", True)
    assert exclusions.check_entity(_faris(), rule).satisfied is True


def test_check_geography_eu_member_state_fails_for_egypt():
    rule = HardRule("H", "Applicants must be based in an EU Member State.", "R-01", True)
    assert exclusions.check_geography(_faris(), rule).satisfied is False
    mena = HardRule("H", "Projects must be located in a MENA country.", "R-02", True)
    assert exclusions.check_geography(_faris(), mena).satisfied is True


def test_check_age_enrolment_band_and_student():
    in_band = HardRule("H", "Applicants must be between 18 and 30 years old.", "R-01", True)
    too_old = HardRule("H", "Applicants must be under 20 years old.", "R-02", True)
    student = HardRule("H", "Applicants must be enrolled students.", "R-03", True)
    assert exclusions.check_age_enrolment(_faris(), in_band).satisfied is True
    assert exclusions.check_age_enrolment(_faris(), too_old).satisfied is False
    assert exclusions.check_age_enrolment(_faris(), student).satisfied is True


def test_check_deadline_passed_and_blockers():
    assert exclusions.check_deadline(0.0, 0).satisfied is False
    assert exclusions.check_deadline(0.0, 0).unclear_reason == "DEADLINE_PASSED"
    assert exclusions.check_deadline(5.0, 1).satisfied is False
    assert exclusions.check_deadline(5.0, 0).satisfied is True


def test_check_cost_against_budget():
    fee = HardRule("H", "A participation fee of EUR 500 applies.", "R-01", True)
    assert exclusions.check_cost(fee, monthly_budget=0.0).satisfied is False
    assert exclusions.check_cost(fee, monthly_budget=900.0).satisfied is True
    free = HardRule("H", "Participation is free for students.", "R-02", True)
    assert exclusions.check_cost(free, monthly_budget=0.0).satisfied is True


def test_apply_exclusions_marks_unmatched_rule_no_checker():
    programme = Programme("p", "P", hard_rules=[
        HardRule("H-1", "The project must have a named academic mentor.", "R-01", True)])
    out = exclusions.apply_exclusions(_faris(), programme)
    assert out[0].satisfied is None
    assert out[0].unclear_reason == "NO_CHECKER"


def test_apply_exclusions_matches_every_fixture_expectation():
    for name in FIXTURE_FILES:
        payload, profile, programme, as_of = load_fixture(name)
        resolved = exclusions.apply_exclusions(profile, programme, now_utc=as_of)
        expected = [(h.id, h.satisfied, h.unclear_reason) for h in programme.hard_rules]
        got = [(h.id, h.satisfied, h.unclear_reason) for h in resolved]
        assert got == expected, name


def test_to_local_accepts_zoneinfo_object_too():
    from zoneinfo import ZoneInfo
    utc = datetime(2026, 12, 18, 16, 0, tzinfo=timezone.utc)
    assert deadlines.to_local(utc, ZoneInfo("Europe/Paris")).hour == 17
    assert deadlines.to_local(utc, "Europe/Paris").hour == 17


# --------------------------------------------------------------------------- checkpoint
def test_pending_items_collects_gaps_from_programme_rows():
    payload, profile, programme, _ = load_fixture("hetic_2026.json")
    state = make_state(programme, profile)
    pending = checkpoint.pending_items(state)
    assert "G-04" in pending          # UNCLEAR
    assert "G-05" in pending          # MISSING
    assert "G-01" not in pending      # VERIFIED
    assert "L-03" not in pending      # PARTIAL is a decision, not a gap


def test_pending_items_includes_failed_and_unclear_hard_rules():
    payload, profile, programme, _ = load_fixture("eu_deeptech_seed.json")
    pending = checkpoint.pending_items(make_state(programme, profile))
    assert "H-01" in pending
    assert "H-02" in pending


def test_record_decision_rejects_short_override_rationale():
    cp = CheckpointState()
    with pytest.raises(RationaleTooShort):
        checkpoint.record_decision(cp, "G-04", "override", "too short")
    assert cp.decisions == {}


def test_record_decision_accepts_15_char_rationale():
    cp = CheckpointState()
    decision = checkpoint.record_decision(cp, "G-04", "override",
                                          "Waitlist export verified today.")
    assert isinstance(decision, Decision)
    assert cp.decisions["G-04"].action == "override"
    assert cp.decisions["G-04"].decided_at_utc.tzinfo is not None


def test_record_decision_confirm_needs_no_rationale():
    cp = CheckpointState()
    checkpoint.record_decision(cp, "G-04", "confirm", "")
    assert cp.decisions["G-04"].action == "confirm"


def test_record_decision_rejects_unknown_action():
    with pytest.raises(ValueError):
        checkpoint.record_decision(CheckpointState(), "G-04", "ignore", "")


def test_sign_off_requires_every_pending_decision():
    cp = CheckpointState()
    with pytest.raises(ValueError):
        checkpoint.sign_off(cp, "Faris", ["G-04", "G-05"])
    assert cp.locked is True


def test_sign_off_requires_responsibility_checkbox():
    cp = CheckpointState()
    checkpoint.record_decision(cp, "G-04", "confirm", "")
    with pytest.raises(ValueError):
        checkpoint.sign_off(cp, "Faris", ["G-04"], responsibility_checked=False)


def test_sign_off_unlocks_and_stamps():
    cp = CheckpointState()
    checkpoint.record_decision(cp, "G-04", "confirm", "")
    checkpoint.sign_off(cp, "Faris", ["G-04"])
    assert cp.locked is False
    assert cp.signed_off_by == "Faris"
    assert cp.signed_off_at is not None
    assert cp.responsibility_checked is True


def test_assert_unlocked_blocks_gated_actions_and_allows_scoring():
    cp = CheckpointState()
    for action in ("export", "drill", "verdict"):
        with pytest.raises(CheckpointLocked):
            checkpoint.assert_unlocked(cp, action)
    checkpoint.assert_unlocked(cp, "score")
    cp.locked = False
    checkpoint.assert_unlocked(cp, "export")


# --------------------------------------------------------------------------- audit
def test_append_record_stores_an_immutable_copy():
    state = make_state()
    payload = {"nested": {"value": 1}}
    record = audit.append_record(state, "test_event", payload)
    payload["nested"]["value"] = 99
    assert record.payload["nested"]["value"] == 1
    assert isinstance(record, AuditRecord)
    assert record.ts_utc.tzinfo is not None


def test_append_record_rejects_non_json_payload():
    state = make_state()
    with pytest.raises(ValueError):
        audit.append_record(state, "bad", {"obj": object()})


def test_render_markdown_has_fallback_banner_threshold_and_overrides():
    payload, profile, programme, _ = load_fixture("hetic_2026.json")
    state = make_state(programme, profile)
    state.scores = {programme.programme_id: scoring.evaluate(profile, programme)}
    state.citations = [{"id": "G-01", "quote_id": "R-06", "verified": True,
                        "ratio": 1.0, "reason": "OVERLAP_OK",
                        "verbatim_quote": "should demonstrate a working prototype"},
                       {"id": "X-9", "quote_id": "UNKNOWN", "verified": False,
                        "ratio": 0.0, "reason": "NO_QUOTE", "verbatim_quote": "fabricated"}]
    checkpoint.record_decision(state.checkpoint, "G-04", "override",
                               "Waitlist export verified in the shared drive.")
    markdown = audit.render_markdown(state)
    assert "[FALLBACK MODE: Deterministic Parser]" in markdown
    assert "THRESHOLD=0.60" in markdown
    assert "Waitlist export verified" in markdown
    assert "Africa/Cairo" in markdown and "Europe/Paris" in markdown
    assert "DROPPED" in markdown


def test_render_markdown_shows_staleness_warning():
    payload, profile, programme, as_of = load_fixture("global_student_hackathon_stale.json")
    snap = RuleSnapshot("p", "n", "u", datetime.fromisoformat(payload["fetched_at_utc"]),
                        "", "", 0, [])
    state = make_state(programme, profile)
    markdown = audit.render_markdown(state, snap, now_utc=as_of)
    assert deadlines.STALE_WARNING in markdown


def test_export_is_blocked_before_sign_off_and_writes_nothing(tmp_path):
    state = make_state()
    target = tmp_path / "state.json"
    with pytest.raises(CheckpointLocked):
        audit.export(state, str(target))
    assert not target.exists()


def test_export_writes_after_sign_off(tmp_path):
    state = make_state()
    checkpoint.sign_off(state.checkpoint, "Faris", [])
    target = tmp_path / "state.json"
    path = audit.export(state, str(target))
    assert pathlib.Path(path).exists()
    assert SessionState.from_json(pathlib.Path(path).read_text()).run_id == "run-test"


# --------------------------------------------------------------------------- forecast
def test_resolve_blockers_marks_rows_resolved():
    payload, profile, programme, _ = load_fixture("hetic_2026.json")
    resolved = forecast.resolve_blockers(programme, ["G-05", "L-03"])
    assert next(r for r in resolved.requirements if r.id == "G-05").evidence is Evidence.VERIFIED
    assert next(r for r in resolved.requirements if r.id == "G-01").evidence is Evidence.VERIFIED
    assert next(r for r in programme.requirements if r.id == "G-05").evidence is Evidence.MISSING


def test_scenario_scores_are_monotonic():
    payload, profile, programme, _ = load_fixture("hetic_2026.json")
    scenarios = forecast.scenario_scores(programme, profile)
    assert scenarios["now"] <= scenarios["blockers_resolved"] <= scenarios["best_case"]
    assert scenarios["best_case"] > scenarios["now"]


def test_ev_of_applying_is_a_documented_estimate():
    assert forecast.ev_of_applying(76.56, 10.0) == 0.3828
    assert forecast.ev_of_applying(76.56, 0.0) == forecast.ev_of_applying(76.56, 0.5)
    assert forecast.ev_of_applying(0.0, 10.0) == 0.0


# --------------------------------------------------------------------------- drill
def test_drill_is_blocked_while_checkpoint_locked():
    payload, profile, programme, _ = load_fixture("hetic_2026.json")
    state = make_state(programme, profile)
    with pytest.raises(CheckpointLocked):
        drill.generate_questions(state)


def test_generate_questions_returns_six_to_eight_with_levels_and_quotes():
    payload, profile, programme, _ = load_fixture("hetic_2026.json")
    state = sign_off_state(make_state(programme, profile))
    questions = drill.generate_questions(state)
    assert 6 <= len(questions) <= 8
    assert {q["level"] for q in questions} <= {1, 2, 3}
    assert all(q["quote_id"].startswith("R-") for q in questions)
    assert all(q["question"] for q in questions)


def test_build_drill_prompt_includes_top_gaps_and_overrides():
    payload, profile, programme, _ = load_fixture("hetic_2026.json")
    state = make_state(programme, profile)
    checkpoint.record_decision(state.checkpoint, "G-04", "override",
                               "Waitlist export verified in the shared drive.")
    prompt = drill.build_drill_prompt(state)
    assert "G-02" in prompt
    assert "HUMAN OVERRIDES TO CHALLENGE" in prompt
    assert "Waitlist export verified" in prompt


# --------------------------------------------------------------------------- fixtures
@pytest.mark.parametrize("name", FIXTURE_FILES)
def test_every_fixture_is_cc0_and_parses(name):
    payload = json.loads((FIXTURES / name).read_text(encoding="utf-8"))
    assert payload["licence"] == "CC0-1.0"
    for key in ("programme_id", "name", "source_url", "fetched_at_utc",
                "deadline_raw", "timezone", "raw_text",
                "expected_worked_profile_overrides", "rubric_inputs"):
        assert key in payload
    for key in ("v_noncash", "a_theme", "hours_required", "u_odds"):
        assert key in payload["rubric_inputs"]
        assert 0.0 <= float(payload["rubric_inputs"][key]) <= 100.0


@pytest.mark.parametrize("name", FIXTURE_FILES)
def test_every_fixture_quote_id_resolves_to_its_chunk(name):
    payload = json.loads((FIXTURES / name).read_text(encoding="utf-8"))
    chunk_map = {c.id: c.text for c in ingest.index_rules(payload["raw_text"])}
    for row in (payload["expected_extraction"]["requirements"]
                + payload["expected_extraction"]["hard_rules"]):
        assert row["quote_id"] in chunk_map, (name, row["quote_id"])
        source_map = {row["quote_id"]: chunk_map[row["quote_id"]]}
        result = verify.verify_item({"quote_id": row["quote_id"],
                                     "verbatim_quote": row["verbatim_quote"]},
                                    source_map)
        assert result.verified is True, (name, row["id"], result.reason)


def test_session_state_scores_accepts_plain_dict_with_profile_hash():
    state = make_state()
    state.scores = {"hetic-2026": 76.56, "_profile_hash": "abc123"}
    restored = SessionState.from_json(state.to_json())
    assert restored.scores["hetic-2026"] == 76.56
    assert restored.scores["_profile_hash"] == "abc123"


def test_no_real_api_keys_anywhere_in_the_tree():
    root = pathlib.Path(__file__).resolve().parent.parent
    suspicious = ("AIza", "gsk_", "sk-", "xoxb-")
    for path in root.rglob("*"):
        if not path.is_file() or path.suffix in {".pyc", ".zip"}:
            continue
        if ".git" in path.parts or "__pycache__" in path.parts:
            continue
        if path.name == "test_core.py":
            continue
        text = path.read_text(encoding="utf-8", errors="ignore")
        for marker in suspicious:
            assert marker not in text, f"possible secret in {path}"


def test_agent_core_has_no_streamlit_or_openbot_imports():
    root = pathlib.Path(__file__).resolve().parent.parent / "agent_core"
    for path in sorted(root.glob("*.py")):
        for line in path.read_text(encoding="utf-8").splitlines():
            stripped = line.strip()
            if not (stripped.startswith("import ") or stripped.startswith("from ")):
                continue
            lowered = stripped.lower()
            assert "streamlit" not in lowered, (path, stripped)
            assert "openbot" not in lowered, (path, stripped)


def test_tzdata_is_declared_in_requirements():
    root = pathlib.Path(__file__).resolve().parent.parent
    assert "tzdata" in (root / "requirements.txt").read_text(encoding="utf-8").lower()


# ------------------------------------------------------------------ audit fixes
def test_parse_deadline_month_first_date_is_ok():
    """D9: the year is present, so a month-first date is not AMBIGUOUS_YEAR."""
    result = deadlines.parse_deadline("December 18, 2026 17:00 Europe/Paris")
    assert result.status == deadlines.OK
    assert result.timezone_name == "Europe/Paris"
    assert result.deadline_utc == datetime(2026, 12, 18, 16, 0, tzinfo=timezone.utc)


def test_parse_deadline_unreadable_text_gets_its_own_note():
    """D9: nothing to parse is a different answer from an ambiguous year."""
    result = deadlines.parse_deadline("See the funder's page for the closing date")
    assert result.status == deadlines.AMBIGUOUS_YEAR
    assert result.deadline_utc is None
    assert result.note.startswith("NO_PARSEABLE_DATE")


def test_assert_unlocked_is_an_allowlist_not_a_denylist():
    """D10: an action the lock does not name is denied, so a new one cannot leak."""
    cp = CheckpointState()
    for action in ("export", "drill", "verdict", "anything", "a_new_gated_action"):
        with pytest.raises(CheckpointLocked):
            checkpoint.assert_unlocked(cp, action)
    for action in ("score", "ingest", "extract", "audit"):
        checkpoint.assert_unlocked(cp, action)


def test_deterministic_parse_keeps_fee_and_enrolment_sentences():
    """D12: cost and enrolment are exclusion categories, so Tier 3 must not drop them."""
    chunks = ingest.index_rules(
        "A fee of EUR 50 applies. Tuition costs EUR 2000. The deposit is EUR 500. "
        "Enrolment closes on 1 March."
    )
    parsed = extract.deterministic_parse(chunks)
    kept = " ".join(row["text"] for row in parsed["requirements"])
    assert "fee of EUR 50" in kept
    assert "Tuition costs" in kept
    assert "deposit is EUR 500" in kept
    assert "Enrolment" in kept
    assert any("fee of EUR 50" in row["text"] for row in parsed["hard_rules"])
    assert all(row["source"] == "regex" for row in parsed["requirements"])
    assert all(row["source"] == "regex" for row in parsed["hard_rules"])


def test_check_entity_rejects_the_panels_own_entity_type():
    """D1 support: 'unincorporated student team' is what the profile form defaults to."""
    rule = HardRule("H", "Applicants must be incorporated in an EU Member State.",
                    "R-01", None, "TIER3_UNASSESSED")
    profile = FounderProfile("Faris", 20, "Egypt", "unincorporated student team",
                             True, 2, 10.5)
    assert exclusions.check_entity(profile, rule).satisfied is False
