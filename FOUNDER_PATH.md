# The founder path

The audit answers one question well: **is this programme worth my hours, and what
exactly does it require of me?** A founder needs more than that on either side of
it. Before applying they need to know which programme to spend the hours on, what
the fund actually gives, what it will ask for, and how the money would be spent.
After applying they need to remember what went out and what came back.

This layer adds those ends. It is built **above** `agent_core` and reuses it: the
ranking scores each programme with the same exclusion checkers and the same
`scoring.evaluate`, so a number in the shortlist is the number on the scorecard.
Nothing in `scoring.py`, `exclusions.py`, `verify.py`, `checkpoint.py`,
`audit.py` or `drill.py` was changed.

```
founder path (new)                          audit (unchanged)
------------------                          -----------------
matching.py     rank programmes             ingest -> [R-xx] index
brief.py        what the fund gives/wants    extract -> verify (0.60)
budget.py       how the award would be split score -> E, C_gen, C_leg, F_prog
business_model  the founder's own answers    HUMAN CHECKPOINT (locked)
followup.py     what went out, what came back verdict / plan / drill / export
```

## The gate line

The human checkpoint still decides everything that leaves the app. One rule,
written once in `agent_core/founder_path.py`:

| Readable while the checkpoint is locked | Requires a signed checkpoint |
| --- | --- |
| the shortlist (ranks, scores, quoted reasons) | any file the founder path writes |
| the fund brief (quotes only) | the audit report and `state.json` export |
| the budget proposal (editable plan) | the action plan and scenario forecast |
| the business-model sheet (your answers) | the gap drill |
| the follow-up tracker (your log) | the per-programme GO / NO-GO verdict |

Why that line: the readable half adds no decision. It shows the core's own scores,
the rulebook's own sentences and the founder's own words. It states no verdict and
commits nothing. The audit's own scorecard (PASS / 54.17 / 86.36 / 76.56) is
already visible before sign-off, so a ranking built from those same numbers does
not widen what a locked run can do.

Every write is gated in the core, before a file is opened:

```python
founder_path.write_text_if_unlocked(checkpoint, path, text)
# -> assert_unlocked(checkpoint, "export") first, so a locked run writes nothing
```

`tests/test_founder_path.py` proves it: five write paths, each one raising
`CheckpointLocked` and leaving no file behind, then the same five writing normally
after a real sign-off. It also proves the layer adds no pending rows, and that no
new module exposes `sign_off`, `record_decision`, `export_audit`, `drill_for` or
`forecast_for`.

## What each module does

| Module | Answers | Refuses to |
| --- | --- | --- |
| `matching.py` | which programme first, and why, quoting the rule that decided it | state a GO / NO-GO |
| `brief.py` | what the fund gives, what it wants to know, what it will ask for later | invent a benefit the rulebook does not state |
| `budget.py` | how the award splits across cost categories, each line quoted, total reconciled to the cent | treat an unnamed category as allowed, or call the plan a commitment |
| `business_model.py` | who pays, for what, and which fund criterion that answer meets | write an answer for the founder |
| `economics.py` | the arithmetic on the founder's own four numbers, and the fund's bars beside them | compute a figure from an input he never typed, or call any figure a market fact |
| `usecases.py` | pasteable use cases tied to a quoted rule, and the best case as arithmetic | invent a customer, a partner, a market size or a next round |
| `costs.py` | what applying costs, line by line, with the total and the share of the award | count a blank line as anything but nothing, or spend anything |
| `scenarios.py` | the three outcomes, the probability the founder gives each, and the expected value | invent a probability, or call a default a market statistic |
| `refresh.py` | whether the funder's page moved since the snapshot, which `[R-xx]` moved, and what that does to the scores | report a change it did not see, or drop the old snapshot when a fetch fails |
| `advice.py` | an optional go / no-go suggestion from his own three numbers, with what each check said | decide anything, gate anything, or unlock anything |
| `followup.py` | what was submitted, when, to whom, the next action and its date, the feedback | send email or touch an account |
| `founder_path.py` | the one entry point the panel uses, and the gate rule in one place | anything the audit already owns |

### The arithmetic

The interview collects four numbers: what one customer pays, how many pay, what it
costs to serve one, and the fixed monthly cost. From those, `economics.compute`
derives contribution per customer, contribution margin, contribution and profit per
month, the break-even number of customers, and revenue and profit per year. Every
figure carries the formula that produced it, with the numbers substituted, and the
label `founder's assumption`. An input the founder has not typed blocks the figures
that need it and names the missing input: a blank box is never read as zero.

`economics.criteria_checks` then takes every rule that sets a revenue, customer or
timeline bar, and puts the founder's computed number beside it: `clears`, `does not
clear`, `blocked`, or `no number in the rule` when the rulebook asks for something
qualitative. It also states what would have to be true, for example the minimum
number of paying customers a month that reaches a revenue bar.

The best case in `usecases.py` is arithmetic on the same numbers: what the award
buys (from the budget plan, every line quoted), what has to be delivered and by
when (from the rulebook's own asks and its parsed deadline), the milestone the
rulebook itself sets, and what revenue, contribution and profit the founder's own
assumptions reach by that date. Where the rulebook says nothing about a next round,
the page says so instead of describing one.

### The cost sheet and the three outcomes

`costs.compute` keeps one editable line per cost the founder can see: his own hours
(times what his hour is worth), the application fee, travel, and any extra line he
types as `label = amount`. A line he leaves blank is counted as nothing and says so;
a line that needs two numbers and has one is `blocked` and names the missing input.
The total is the sum of the line amounts, and it prints the sum with its own numbers
(`400.00 + 25.00 + 60.00 = 485.00 EUR`) plus the share of the award it represents.
Nothing here is spent, reserved or committed.

`scenarios.forecast` then values the three outcomes against that total: the award
minus the cost if he wins, minus the cost if he is delayed, minus the cost if he is
rejected. Each outcome carries the probability the founder gives it, and the expected
value is the sum of probability times value, printed with the numbers substituted.
When he has not set probabilities, `default_probabilities` derives a starting point
from the audit's own gate, `C_gen` and `C_leg`, and the page labels it as such: a
default derived from his own audit scores, not a market statistic. Probabilities that
do not sum to 100 are shown with the total and not corrected.

The rejection case names the actual defect that would sink the application: the
weakest requirement or hard rule in this audit, with its `[R-xx]` sentence quoted and
the reason attached. When the audit found no blocking defect, the page says the
rejection case is about the field, not the rulebook.

The win-only line is not part of the cost to apply. Reporting and admin that lands only
if he wins is held separately (`win_only_total`) and subtracted from the winning outcome
alone, so two programmes with the same cost to apply still differ once the win is
counted. The total card names the cost to apply and the win-only amount beside it.

A positive expected value that rests on a long shot says so. Below a 10% winning
chance, the page prints a note beside the number, not in place of it: one application
is far more likely to lose the cost than to win the award, and the number stays as he
set it.

### The go / no-go suggestion, which is his

`advice.go_no_go` is off until the founder turns it on. It looks at three things he can
see on the same page and says what each one said: eligibility (the audit's gate),
his own winning probability against the floor he sets, and the sign of the expected
value. It then prints one sentence that ends by handing the decision back, and the
basis line says it is advice, not a verdict. It unlocks nothing and it is not one of the
gated actions: the checkpoint is still the only thing that unlocks a verdict, a drill or
an export, and the page says so under the suggestion.

### Re-reading the rulebook

`refresh.refresh_programme` fetches the programme's own page over plain HTTP, splits
it into sentences, and compares them with the snapshot the run was scored on. A
reworded sentence is named on both sides, and every row that cited it is flagged
`RULEBOOK_CHANGED` with its verdict set back to unclear: the tool does not guess what
a reworded rule means, a human reads it again. The gate and `F_prog` are recomputed
before and after and shown side by side. When the affected row was already unclear,
the score cannot move, and the report says that instead of implying a change. When the
page cannot be read, the status is `UNREACHABLE`, the reason is printed, and the old
snapshot stays in place with its age.

### The ranking basis

1. **eligibility** `PASS > CONDITIONAL > NOT_ASSESSED > FAIL`
2. **fit** `F_prog`, highest first
3. **time feasibility** `T_feas`, highest first
4. **deadline proximity** the soonest deadline first

Every row carries four reasons (eligibility, fit, time, deadline) and one
comparison against the row above it, so "why is this third" always has an answer.
The deciding rule is quoted from the snapshot's own `[R-xx]` chunk: the failing
rule for a FAIL, the undecidable rule for a CONDITIONAL, the first rule checked
for a PASS.

Note on the third key: `T_feas` is also 10% of `F_prog`, so it can only separate
two programmes whose fit is equal. In practice that is the FAIL tier, where fit is
0.00 for everyone, which is exactly how EU DeepTech (T_feas 35.0) and the stale
hackathon (T_feas 100.0) are ordered.

### Money in the budget plan

* An eligible category the rulebook names gets an allocation and the rule on the line.
* A category the rulebook does not name gets **zero**, marked `unsupported`. The
  founder can opt in with "allocate to categories the rulebook does not name"; the
  line is then marked `unquoted_founder_choice` and still quotes no rule.
* A category the rulebook rules out, or states as a cost the applicant pays
  ("a travel fee may apply"), gets zero, marked `ineligible`.
* The total reconciles to the award in whole cents, with the rounding remainder on
  the largest line and a note saying so.

## The journey, point by point

The founder listed fourteen things he needs to know. Each is marked for what is
actually built. "Existing" means the audit already did it and this layer did not
touch it.

| # | What he asked for | Status | Where |
| --- | --- | --- | --- |
| 1 | what the fund needs to know about them | covered | `brief.wants_to_know`, quote per line |
| 2 | how the fund helps | covered for what the rulebook states | `brief.gives` (money / mentorship / space / credits) plus `brief.costs`; a benefit the rulebook never mentions is listed as not stated, never filled in |
| 3 | which programme suits them and why | covered | `matching` shortlist, four reasons per row |
| 4 | the deadlines | covered | existing status strip, plus deadline proximity in the shortlist and the deadline quote in the brief |
| 5 | what is required of them | covered | existing requirements and citations, plus `brief.asks_later` |
| 6 | whether they have it, and at what percentage | covered (existing) | `C_gen` / `C_leg` percentages and per-row evidence |
| 7 | their legal compliance | covered (existing) | `C_leg`, `B_leg` |
| 8 | their timing | covered (existing) | `T_feas`, hours remaining, DST-safe deadline cards |
| 9 | forecast scenarios on the latest data | partial | the three scenarios exist (`now`, `blockers_resolved`, `best_case`) and a stale snapshot raises a warning; "latest" means the stored snapshot, the app does not re-fetch the rulebook |
| 10 | pricing and the right business model | covered for arithmetic, partial for pricing | `business_model` plus `economics`: contribution margin, break-even, monthly and annual projection from his own price, and the fund's bars beside them. It does not propose a price, because a suggested price would be invented |
| 11 | the gaps and questions to train on | covered (existing) | the post-checkpoint drill, Level 1 to 3 |
| 12 | the use cases and the best-case scenario | covered, with a caveat | `usecases.py`: named use cases tied to quoted rules and marked as suggestions to edit, plus the arithmetic best case. A use case is a draft sentence, not a claim |
| 13 | how to spend the money that comes in | covered | `budget`, reconciled and quoted, a plan for a human to edit |
| 14 | follow-up and feedback | covered | `followup`, stored in `state.json` |

Not built: a **suggested price** (point 10). The arithmetic works on the price he
types; proposing one would be inventing a market fact. Nothing else on the list is
claimed.

## Running it

```bash
pytest -q tests/test_founder_path.py     # 62 tests: the layer, the gate, the panel
pytest -q tests/test_economics.py        # 31 tests: the arithmetic and the two sections
pytest -q                                # the whole suite, 238 tests
streamlit run ui/app.py                  # the panel: founder path, then the audit
```

Zero spend: standard library only, no new dependency, no network, no model. The
new modules do not import `requests`, `urllib` or `smtplib`; `followup.py` is
tested for that.

## Limits worth knowing

* The arithmetic is only as good as the four numbers, and it says so on every
  figure. It does not model churn, seasonality, currency movement or hiring.
* The brief and the budget read the rulebook with patterns. They are conservative
  on purpose: a sentence has to be about money before it can name a cost category,
  and a benefit has to be stated before it is shown. A rulebook that phrases a
  benefit in a way the patterns do not recognise shows up as "not stated" rather
  than as a guess. That is the safe direction, and it is visible in the panel.
* `award_from_rulebook` takes the largest amount the rulebook states as an award,
  and marks it a cap when the sentence says "up to". A rulebook that states a
  total budget rather than a per-team award will be read as the award.
* The tracker stores dates as `YYYY-MM-DD` and validates them. It sorts and flags
  overdue actions; it does not notify anyone.
