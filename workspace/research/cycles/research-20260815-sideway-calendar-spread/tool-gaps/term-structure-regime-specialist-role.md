# Tool Gap: Calendar Spread Regime Specialist

## Required research capability

Run `tx-term-structure-carry` as a `regime_specialist` with a frozen non-empty subset of deterministic Regimes. The current research target is `Sideway × Low/Normal`; every other or uncertain Regime must remain cash.

## Current deterministic limitation

`validate_term_structure_declaration` accepts `return_seeking` only for Calendar Spread Carry and requires all Bull, Bear, and Sideway directions with all Low, Normal, and High volatility states. A Schema v5 Candidate matching the active research Context therefore fails before performance backtesting.

## Safety properties that must remain unchanged if implemented

- One spread position maximum, fixed one-to-one near and next legs.
- No single-leg exposure or held-leg substitution.
- Prior-only curve reference distribution.
- Explicit held-pair settlement-to-settlement P&L.
- Pair-change cash period, expiry safety, liquidity checks, complete round trips, and no same-period reversal.
- Forbidden and uncertain Regimes must have zero exposure.
- No Signal, Paper, Risk, Broker, Automation, or Live authority is granted by this research capability.

## Current effect

The Sideway calendar-spread Candidate and all performance backtests are blocked. Running the existing all-Regime `return_seeking` version would answer a different question and is not an acceptable workaround.
