# Anxiety Fighter

**One sentence:** drop in any funder's rulebook and get a quote-verified verdict, a
confidence band, and a sign-off trail a funder can audit - before you spend ten hours
drafting an application you were never eligible for.

Anxiety Fighter reads a programme's rules, extracts every requirement with the exact
`[R-xx]` sentence that supports it, throws away anything it cannot quote, scores fit,
and then **stops** at a hard human checkpoint. Nothing is exported, drilled or
actionable until a named person reviews the risky rows and signs.

---

## Architecture

```
                    +--------------------------------------------+
  rulebook text --> | agent_core.ingest.py                       |
  (paste or fetch)  |  snapshot . [R-01..R-N] index . PII redact |
                    +----------------------+---------------------+
                                           v
                    +--------------------------------------------+
                    | agent_core.extract.py                      |
                    |  Tier 1 free LLM -> Tier 2 Ollama -> Tier 3 |
                    |  deterministic parser (never raises)        |
                    +----------------------+---------------------+
                                           v
                    +--------------------------------------------+
                    | agent_core.verify.py     THRESHOLD = 0.60  |
                    |  quote_id + verbatim_quote, else DROPPED    |
                    +----------------------+---------------------+
                                           v
                    +--------------------------------------------+
                    | agent_core.scoring.py + exclusions.py      |
                    |  E . C_gen . C_leg/B_leg . T_feas . F_prog |
                    |  [F_low, F_high] . STABLE / AMBIGUOUS      |
                    +----------------------+---------------------+
                                           v
        +-----------------------------------------------------------------+
        |            MANDATORY HUMAN CHECKPOINT   (locked)                |
        |  per-row: Confirm / Override / Flag                             |
        |  rationale >= 15 chars for Override or Flag                     |
        |  named signer + "I take responsibility"                         |
        +----------------------+------------------------------------------+
                               v   only after sign-off
        +-----------------------------------------------------------------+
        | Action Plan + Scenario Forecast . Gap Drill L1-L3 . Export      |
        |   audit_report.md  +  state.json                                |
        +-----------------------------------------------------------------+
```

Above that core sits the **founder path**: a ranked shortlist across several
rulebooks, a fund brief, a budget plan, a guided business-model interview with the
arithmetic that follows from it (margin, break-even, projection, the fund's bars
beside the founder's numbers), pasteable use cases with an arithmetic best case, and
a follow-up tracker, plus what applying costs itemised against the three outcomes with
the founder's own probabilities and the expected value, and a re-read of the funder's
own page that names any `[R-xx]` that moved and what it does to the scores. It reads the
same core and adds no verdict of its own; every file it writes goes through the same
checkpoint. See [FOUNDER_PATH.md](FOUNDER_PATH.md).

Three surfaces sit on that core and never duplicate it:

| Surface | File | Role |
| --- | --- | --- |
| Judge-facing panel | `ui/app.py` | one screen: founder path, then status strip, 5 scorecard cards, citation audit, the lock, gated tabs |
| Bot surface | `openbot_adapter/tools.py` | exactly 3 tools; no checkpoint, no audit, no export |
| Offline proof | `demo_replay.py` | `python -m demo_replay`: all 4 fixtures, no keys, re-verifies every quote, exports an audit report |

`ui/app.py` and `demo_replay.py` share one orchestration path (`demo_replay.run_programme`),
so what the demo prints is what the panel shows.

---

## Ownership split: what is OpenBot, what is mine

| Concern | OpenBot (`openbot_adapter/`) | Mine (`agent_core/`, `ui/`) |
| --- | --- | --- |
| Rulebook ingestion | `ingest_bot` calls `tool_ingest_rulebook` | `ingest.py`: snapshot, `[R-xx]` indexing, PII redaction, UTC stamp |
| Extraction | `extract_audit_bot` calls `tool_extract_and_verify` | tier cascade, strict JSON schema, prompt build, deterministic parser |
| Citation checking | bot reports dropped items, cannot re-admit them | `verify.py`: 0.60 overlap or 15-char substring inside the exact chunk |
| Scoring | `tool_score_and_gate` returns numbers only | `scoring.py`: pure functions, no LLM, no I/O |
| Hard exclusions | not exposed | `exclusions.py`: 5 deterministic checkers, `NO_CHECKER` -> UNCLEAR |
| **Human checkpoint** | **no tool exists for it** | `checkpoint.py`: hard lock, rationale length, sign-off, `assert_unlocked` |
| Audit trail | not exposed | `audit.py`: append-only JSONL, markdown renderer, locked `export()` |
| Gap drill | `drill_coach_bot` holds **zero** tools and runs only after sign-off | `drill.py`: `assert_unlocked` first, then questions |
| UI | none | `ui/app.py` |

The bot layer can compute a verdict. It cannot pass the gate. That is the whole design:
the tool surface is the permission boundary, not a prompt instruction.

**Gate states:** `PASS`, `FAIL`, `CONDITIONAL`, and `NOT_ASSESSED`. `NOT_ASSESSED` means no
eligibility rule could be extracted from the rulebook, so nothing was checked against a rule;
it is never shown as a pass, and it carries a sentence saying so. The demo replay evaluates
clock-dependent checks (deadline, hours left, staleness) at each fixture's own
`expected_as_of_utc`, so the published numbers do not decay; a live run with no as-of uses the
wall clock and a passed deadline fails there.

---

## Judging criteria map

Verified HETIC 2026 weights: **25 / 20 / 20 / 15 / 10 / 10** (sums to 100).

| Weight | Criterion | Where to look |
| --- | --- | --- |
| 25% | Business value and time saved | `agent_core/audit.py` + `agent_core/forecast.py` + `TIME_SAVED_REPORT.md` |
| 20% | Human judgment by design | `agent_core/checkpoint.py` (`assert_unlocked`, `record_decision`, `sign_off`, hard UI lock) |
| 20% | Agent design and reliability | `agent_core/extract.py` (3-tier cascade), `agent_core/verify.py` (0.60 overlap verifier), `agent_core/scoring.py` + `agent_core/exclusions.py` (pure Python) |
| 15% | Frugality and accessibility | Free-tier LLM primary + Tier-3 deterministic fallback, zero paid keys required, `python -m demo_replay` |
| 10% | User experience | `ui/app.py` single-screen panel over `SessionState` |
| 10% | Documentation and responsible AI | `audit.render_markdown`, `AI_DISCLOSURE.md`, CC0 synthetic fixtures, zero PII |

Verified against the HETIC 2026 rules page.

---

## Quickstart

```bash
pip install -r requirements.txt          # streamlit, pydantic, requests, tzdata

streamlit run ui/app.py                  # the panel
python -m demo_replay                    # all 4 fixtures, offline
pytest -q                                # 238 tests: core, integration, founder path
pytest -q tests/test_founder_path.py     # just the founder path (62 tests)
pytest -q tests/test_economics.py        # the founder-path arithmetic (31 tests)
```

No API key is required for any of the three. Each fixture ships its own recorded
extraction, so an offline run replays that payload through the core's `[R-xx]` verifier
and the status strip says `RECORDED EXTRACTION`. A rulebook with no recorded extraction
(a pasted one, or a fixture without `expected_extraction`) goes through the tier cascade:
with no `GEMINI_API_KEY` / `GROQ_API_KEY` / `OLLAMA_BASE_URL` it lands on Tier 3 and the
status strip says `FALLBACK MODE: DETERMINISTIC PARSER`.

**Which numbers come from which.** `python -m demo_replay` prints two tables and says so in
the header. The **RECORDED** table is the published one (HETIC 54.17 / 86.36 / 76.56 PASS,
EU DeepTech FAIL 0.00): it is arithmetic on each fixture's stored extraction, re-verified
citation by citation. The **TIER-3** table is the same four rulebooks through the
deterministic parser with no model at all: every row it parses is `UNCLEAR` by design, so it
does **not** reach the worked example, and the demo says `DOES NOT reproduce` for the three
fixtures where that is true. What Tier 3 *can* do on its own is reject: the five exclusion
checkers run on every hard rule, so EU DeepTech still comes out `FAIL 0.00` with no model
and no stored answer.

Turning **Simulate 429 / force Tier-3 fallback** on skips the recorded payload and runs the
deterministic parser instead, so the two toggle states genuinely differ: the badge flips to
`FALLBACK MODE: DETERMINISTIC PARSER` and the scorecard shows the model-free numbers. That
is the live proof the product survives a rate-limited LLM.

Windows: `tzdata` is in `requirements.txt` on purpose. Without it `zoneinfo.ZoneInfo("Europe/Paris")`
raises `ZoneInfoNotFoundError`.

---

## The 4 fixtures

`data/sample_programmes/` holds four CC0-1.0 JSON fixtures:

| Fixture | What it proves |
| --- | --- |
| `hetic_2026` | the worked example: E=PASS, C_gen=54.17, C_leg=86.36, B_leg=True, F_prog=76.56 |
| `eu_deeptech_seed` | rule `[R-04]` fails the gate: E=FAIL, F_prog=0.0, instant rejection |
| `mena_youth_climate_grant` | two ambiguous rules: E=CONDITIONAL (x0.7), band spread > 15 pts, AMBIGUOUS |
| `global_student_hackathon_stale` | snapshot 14 days old + deadline passed: STALE DATA WARNING + deadline hard failure |

Each fixture carries `rubric_inputs` (`v_noncash`, `a_theme`, `hours_required`, `u_odds`)
on the same 0-100 scale as `C_gen` / `C_leg` / `T_feas`, and
`expected_worked_profile_overrides` so the published numbers reproduce exactly.

---

## Safety properties a reviewer can check in a minute

1. `openbot_adapter/tools.py` exposes `tool_ingest_rulebook`, `tool_extract_and_verify`,
   `tool_score_and_gate`. `EXPOSED_TOOLS` lists exactly those three. The adapter imports the
   orchestration helpers by name rather than as a module object, so there is no `pipeline`
   attribute to reach `apply_decisions` / `sign_off_state` / `export_audit` through, and the
   core symbols it may touch are pinned to `ALLOWED_CORE_SYMBOLS`. No attribute named
   `checkpoint`, `sign_off`, `record_decision`, `export` or `audit` exists on the module.
2. `python -m demo_replay` prints `assert_unlocked('export' | 'drill' | 'verdict') ->
   CheckpointLocked` **before** sign-off and `passes` after. It also proves a 10-character
   rationale is rejected.
3. `.gitignore` blocks `.env`, and `.env.example` ships empty values only. No key is in git.
4. `run_id` is validated against `^run-[0-9a-z]{12}$` before it touches the filesystem, so a
   model-supplied id cannot walk out of `./runs/`.

---

## Licence

Code: MIT. The four fixtures in `data/sample_programmes/` are **CC0-1.0** (public domain
dedication) so a judge can reuse them freely. No real programme text, no personal data.
