# Qualified Single-Day Paper Queue — Implementation Plan

## Scope

Implement only a disabled, deterministic admission queue for future fully-qualified TMF day-flat strategies. It does not activate a strategy, alter the active fixed Paper operation, or enable Live.

## Delivery order

1. Version the Mandate/Risk/fast-path policy for the future simulation-only TWD 6,000 cap; preserve the current fixed TWD 4,000 Context.
2. Add a small queue contract with immutable admission evidence, deterministic first-qualified-first-scheduled ordering, one trial day and a mandatory post-trial pause.
3. Extend Risk/Portfolio/OPS validation so a queued strategy must carry its frozen stop, stress cost, one-contract limit, day-flat requirement and <= TWD 6,000 planned loss.
4. Add disabled Automation Definition/Registry bindings only after the queue contract and Release identity exist. Never enable the Automation during implementation.
5. Run targeted tests, full required Release tests, preflight, independent QA, rollback rehearsal and control-plane verification.

## Non-goals

- No new strategy discovery, qualification, Paper activation, Live order, data source, Broker behavior or current fixed Paper modification.
- No PnL-driven auto-rejection or auto-promotion.
- No multi-strategy or Agent-selected same-day portfolio.
