# AI Disclosure

I built Anxiety Fighter as a submission for the HETIC 2026 brief. This page states exactly
where AI is used inside the product, where it is not, and what I am not claiming.

## What is OpenBot and what is mine

OpenBot is the agent runtime. It supplies the bot definitions, the tool-calling loop, and the
YAML that declares what each bot may and may not do. That is `openbot_adapter/`.

The thinking is mine. `agent_core/` is plain Python - standard library, `pydantic`, `tzdata`,
`requests` - with zero Streamlit or OpenBot imports. It holds the sentence splitter, the
`[R-xx]` indexer, the PII redactor, the citation verifier, the scoring functions, the
exclusion checkers, the checkpoint, the audit log, the forecast and the drill. If every LLM
in the world went down mid-demo, that package would still produce the same numbers.

I am not claiming OpenBot wrote my scoring. I am claiming OpenBot is the reason the bot layer
*can* only compute - it has no tool that can sign, unlock or export.

## Every LLM call the product can make

Maximum **2 calls per run**. Temperature 0.1. Free-tier primary. Zero paid runtime credits.

| # | Call | Where | Purpose | If it fails |
| --- | --- | --- | --- | --- |
| 1 | Extraction | `agent_core/extract.py` -> `call_llm` | turn redacted `[R-xx]` chunks into typed requirements + hard rules with `quote_id` and `verbatim_quote` | 429 / timeout / missing key / invalid JSON cascades Tier 1 -> Tier 2 -> Tier 3 deterministic parser. The UI shows `FALLBACK MODE: DETERMINISTIC PARSER`. Never raises to the UI. |
| 2 | Post-checkpoint drill | `agent_core/drill.py` | 6-8 skeptical questions anchored to the lowest-scoring rows and every human override | falls back to deterministic gap-anchored templates, so the drill never crashes during judging |

Tier 2 (Ollama) is skipped entirely when `OLLAMA_BASE_URL` is unset. Tier 3 makes no network
call at all.

**No LLM decides any of these:** the eligibility gate, `C_gen`, `C_leg`, `B_leg`, `T_feas`,
`F_prog`, the confidence band, any exclusion, the checkpoint state, the audit record, or the
export. Those are pure functions in `agent_core/`. The LLM's only job is to propose rules; the
verifier decides whether a proposed rule is allowed to exist.

## The one place AI is deliberately kept out

The human checkpoint. No bot tool can record a decision, sign off, or export. A named person
types their name, ticks "I take responsibility for this decision", and every override carries a
rationale of at least 15 characters into an append-only log. If the core's `assert_unlocked`
still says locked, the Action Plan, the Gap Drill and the Export stay shut - including for me
during the demo.

## Where the AI can be wrong, and what the product does about it

- **Hallucinated rules.** Every extracted item must carry a `quote_id` and a quote that
  overlaps its own chunk at >= 0.60, or appears verbatim (15+ chars) inside that chunk.
  Anything else is dropped and shown in the UI under *Dropped / flagged* as
  `UNVERIFIED_EXTRACTION`. It is never scored.
- **Missed rules.** Tier 3 is regex-and-keyword grade. Unusual phrasing will be missed. That is
  why the panel shows `degraded` and why the gate is a human's to pass, not a parser's.
- **Stale snapshots.** Over 7 days old and the status strip shows a STALE DATA WARNING. The
  deadline parser refuses to invent a missing year or timezone: it returns
  `AMBIGUOUS_YEAR` / `AMBIGUOUS_TIMEZONE` and shows no Cairo/Paris conversion at all.
- **Ambiguity.** When the confidence band spans more than 15 points, the card reads
  `AMBIGUOUS: human must resolve the flagged rules` instead of a single confident number.

## How this document was produced

I wrote the code with AI assistance, and I am saying so rather than hiding it: an AI pair
programmer helped me draft modules and the UI. The design decisions, the contracts, the tests
and every number in the submission are mine to defend - which is exactly the standard the
checkpoint in the product applies to its own users. If a judge asks why a function looks the
way it does, I am expected to answer, and I can.

**UNVERIFIED:** the exact wording of the HETIC AI-disclosure template. This page follows its
structure (first person, calls enumerated, limits stated). If the brief's template differs,
the template wins and this text gets rewritten into it.
