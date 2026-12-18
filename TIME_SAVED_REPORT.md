# Time Saved Report

What Anxiety Fighter saves is not typing. It is the ten hours you spend on an application you
were never eligible for, and the four hours you spend hunting for the clause that actually
disqualifies you.

Every number on this page is labelled. **ESTIMATE** means a reasoned prior, not a measurement.
**UNVERIFIED** means I could not confirm it against a live source and you should not quote it
as fact.

## The model

For each programme, the decision is:

```
ev_of_applying(fit, hours_required, p_win=0.05) = fit * p_win / hours_required
```

That is the formula `agent_core/forecast.py` actually computes: a rate of expected fit points
per hour of work, with `hours_required <= 0` floored to 0.5 h so the division is safe. There is
no value constant and no cost subtraction in the implementation, and this page does not claim
one. `python -m demo_replay` prints one row per fixture. The `p_win = 0.05` default is a
**stated prior**, not a measured win rate - **ESTIMATE**. The constant that converts `fit`
(0-100) into a value is a **STATED ASSUMPTION inside `forecast.py`**, so treat the EV column as
a relative ranking between programmes, not as currency - **UNVERIFIED**.

Manual effort is decomposed as:

| Manual step | Hours | Label |
| --- | --- | --- |
| Read the full rulebook and highlight obligations | 1 - 2 | ESTIMATE |
| Build a requirements checklist by hand | 1 - 2 | ESTIMATE |
| Draft the application against that checklist | 6 - 9 | ESTIMATE |
| Re-read the legal / eligibility clauses to be sure | 1 - 2 | ESTIMATE |
| **Total per application** | **10 - 15** | ESTIMATE |

Anxiety Fighter's equivalent is a **15 minute triage** (0.25 h): paste or pick the rulebook,
read the scorecard, read the citation audit, sign the checkpoint.

## Across the four fixtures

| Fixture | Manual | Anxiety Fighter | Verdict | Hours avoided |
| --- | --- | --- | --- | --- |
| `hetic_2026` | 10 - 15 h (ESTIMATE) | 0.25 h (ESTIMATE) | **E = PASS**, C_gen 54.17, C_leg 86.36, B_leg True, **F_prog 76.56** - apply, with 1 legal blocker to close first | ~0.75 - 1.75 h on triage; the checklist itself is the head start |
| `eu_deeptech_seed` | 10 - 15 h (ESTIMATE) | 0.25 h (ESTIMATE) | **E = FAIL** on `[R-04]` (incorporated entity, 12-month history), **F_prog 0.00** - reject in the first minute | **9.75 - 14.75 h** |
| `mena_youth_climate_grant` | 10 - 15 h (ESTIMATE) | 0.5 h (ESTIMATE) | **E = CONDITIONAL** (x0.7), band spread > 15 pts -> `AMBIGUOUS`, 2 rules need a human | ~1 - 2 h on triage; the human still spends the rule-resolution time, which is the point |
| `global_student_hackathon_stale` | 10 - 15 h (ESTIMATE) | 0.25 h (ESTIMATE) | **STALE DATA WARNING** (snapshot 14 days old) + deadline hard-fail | **9.75 - 14.75 h** |

The two rejected fixtures alone account for **19.5 - 29.5 hours** of drafting that never
happens - **ESTIMATE**, because the manual figure is a prior, not a stopwatch.

The two live fixtures cost about **0.75 hours of triage** in total (0.25 h + 0.5 h) instead of
**20 - 30 hours**
of undifferentiated reading and drafting - **ESTIMATE**.

The worked-example numbers are the ones I can defend exactly, because
`tests/test_core.py` asserts them:

- `E == Gate.PASS`
- `C_gen == 54.17` (6.50 / 12 x 100, tol 0.01)
- `C_leg == 86.36` (9.50 / 11 x 100, tol 0.01), `B_leg == True`
- `F_prog == 76.56` (tol 0.01)
- `eu_deeptech_seed`: `E == Gate.FAIL`, `F_prog == 0.0`, citation `[R-04]`

Those are arithmetic on the fixture, not estimates.

## What is explicitly UNVERIFIED

1. **Manual effort of 10 - 15 hours per application.** A reasoned prior from the shape of the
   work. Nobody was timed. Treat the ranges as a model, not a measurement.
2. **`p_win = 0.05`.** A stated prior. Real win rates vary by programme, by field and by how
   good the founder is. Changing it changes the EV ordering.
3. **`ev_of_applying` as a ranking.** It is `fit * p_win / hours_required`, a rate per hour
   with no currency in it. The EV column ranks programmes; it does not price them.
4. **The four fixtures.** CC0-1.0 synthetic reconstructions modelled on public rules. They are
   not the funders' live pages, and HETIC 2026's rules may have changed since the fixture was
   written. Always re-check the official page - which is why the product shows a STALE DATA
   WARNING past 7 days.
5. **Tier-3 extraction recall.** The deterministic parser is regex-and-keyword grade. I have not
   benchmarked it against a labelled corpus of real rulebooks, so "it catches most rules" is an
   expectation, not a measurement. The citation audit is what protects you from the ones it
   does catch wrongly.
6. **The 0.60 overlap threshold.** A heuristic, chosen to separate a real paraphrase from an
   invented sentence. It is not tuned on a labelled set.
7. **Time to close a blocker** (`hours_to_fix`, default 1.0). A placeholder per requirement.
   Real blocker-closing time is programme-specific and human.

## The honest summary

The product's claim is narrow and checkable: **it stops you drafting for a programme that
fails a hard rule, and it shows you the exact sentence that says so.** The hours it saves are
real; the size of that saving is an ESTIMATE built on a manual-effort prior, and this page says
so instead of quoting a confident number I cannot support.
