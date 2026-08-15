# Resolved Tool Gap: Calendar Spread Regime Specialist

Status: resolved by Backtest Engine 1.46.0 offline milestone verification on 2026-08-15.

## Required research capability

Run `tx-term-structure-carry` as a `regime_specialist` with a frozen non-empty subset of deterministic Regimes. The current research target is `Sideway × Low/Normal`; every other or uncertain Regime must remain cash.

## Prior deterministic limitation

`validate_term_structure_declaration` accepts `return_seeking` only for Calendar Spread Carry and requires all Bull, Bear, and Sideway directions with all Low, Normal, and High volatility states. A Schema v5 Candidate matching the active research Context therefore fails before performance backtesting.

## Safety properties that must remain unchanged if implemented

- One spread position maximum, fixed one-to-one near and next legs.
- No single-leg exposure or held-leg substitution.
- Prior-only curve reference distribution.
- Explicit held-pair settlement-to-settlement P&L.
- Pair-change cash period, expiry safety, liquidity checks, complete round trips, and no same-period reversal.
- Forbidden and uncertain Regimes must have zero exposure.
- No Signal, Paper, Risk, Broker, Automation, or Live authority is granted by this research capability.

## Resolution

`tx-term-structure-carry` now accepts `regime_specialist` with a frozen non-empty Regime subset, explicit uncertain prohibition, and cash fallbacks. The existing all-Regime `return_seeking` contract remains unchanged. Two targeted specialist tests, all 41 `TermStructureCarryTests`, and the combined 154 Backtest and Strategy CLI tests passed. This is an offline research capability only and grants no operational authority.
