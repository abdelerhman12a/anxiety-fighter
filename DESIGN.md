# Anxiety Fighter — DESIGN.md

## Product Identity
**Deterministic Grant & Eligibility Audit Ledger.** A precision compliance and human-judgment workbench where every extracted requirement is anchored to a `[R-xx]` rulebook quote, deterministic Python formulas compute fit and feasibility, and a hard UI/core checkpoint gates every downstream action (`Action Plan`, `Gap Drill`, `Audit Export`) until a named human signs off.

Not a generic dark-mode SaaS dashboard. Every surface behaves like a structured audit ledger: flat, dense where evidence belongs, and unornamented except where deterministic status or human sign-off requires focus.

## Color Tokens (aligned with `.streamlit/config.toml`)
- **Ground:** `#0b0f19`
- **Surface (ledger panels):** `#111827`
- **Inset surface (verbatim quotes, code proofs):** `#0d1320`
- **Hairline borders:** `#1f2937` (default), `#2b3648` (hover/emphasis)
- **Ink:** `#f1f5f9` (primary), `#94a3b8` (secondary), `#64748b` (muted/indices)
- **Deliberate Action Accent (one primary accent):** `#3b82f6` (primary CTA, active fixture button, quote border accent)
- **Semantic Status Tokens (strictly bound to deterministic states):**
  - Pass / Signed / Verified: `#22c55e` border/accent, `#4ade80` numeral, `#072415` tint
  - Conditional / Fallback / Unclear: `#f59e0b` border/accent, `#fbbf24` numeral, `#291c07` tint
  - Fail / Blocked / Locked: `#ef4444` border/accent, `#f87171` numeral, `#2a0f14` tint

## Typography
- **UI & Headings:** System sans-serif (`sans serif` from `.streamlit/config.toml`), tight tracking (`-0.015em`) on the masthead title.
- **Evidence, IDs & Numerals:** `ui-monospace, SFMono-Regular, Menlo, monospace` for `[R-xx]` quote IDs, audit stamps, and verbatim rulebook excerpts; `font-variant-numeric: tabular-nums` on all scorecard figures, deadlines, and percentages.

## Elevation & Radius Dose Caps
- **Zero drop shadows** on routine cards, metadata cells, pipeline rail, drill cards, or masthead — flat `#111827` ledger surfaces separated by `1px` hairlines.
- **Single Elevated Surface:** Elevation (`box-shadow` + `1.5px` semantic border) is reserved exclusively for the **Human Checkpoint Gate** (`.af-lock`) because it is the single required human decision before anything unlocks.
- **Radii:**
  - `4px`: `[R-xx]` audit stamps (`.af-stamp`), verbatim quote blocks (`.af-quote`), readiness track. No `999px` pill badges.
  - `8px`: Unified pipeline rail, unified metadata bar, scorecard tiles, verdict banners, drill cards.
  - `10px`: Human Checkpoint Gate panel only.

## Structural Anti-Slop Decisions
1. **No decorative hero emoji or gradient banner:** Flat editorial audit masthead with a clean `1px` bottom rule and right-aligned active programme + execution tier stamp.
2. **Unified 6-stage pipeline rail:** Replaces 6 floating cards with one bordered 6-column ledger rail (`01`..`06`) separated by `1px` vertical hairlines and a `2px` bottom semantic indicator.
3. **Unified metadata ledger bar:** Replaces 5 shadowed cells with one horizontal hairline-divided ledger bar for Cairo/Paris DST deadlines, hours remaining, snapshot freshness, and execution tier.
4. **Restrained 5-card scorecard:** Flat tiles with `2px` top semantic accent rule (only green/amber/red when meaningful; `#334155` when neutral) and `tabular-nums` alignment.
5. **Anchored Human Checkpoint Gate:** Elevated lock banner, crisp `4px` audit stamps (`BLOCKED`, `MISSING`, `UNCLEAR`), left-accented verbatim `[R-xx]` quote blocks, `4px` readiness bar, and explicit signer/responsibility sign-off.
