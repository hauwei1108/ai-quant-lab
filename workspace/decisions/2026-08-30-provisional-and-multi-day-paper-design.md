---
decision_schema_version: 1
decision_id: provisional-and-multi-day-paper-design-20260830
date: 2026-08-30
owner: Repository Owner
status: approved_for_phased_implementation_disabled_until_release
decision_source: Owner completed grill-me choices in this thread and selected formal recording plus phased implementation
decision_type: strategy_admission_multi_day_paper_portfolio_risk_and_live_ready_architecture
supersedes:
  - qualified-single-day-paper-queue-20260829
extends:
  - regime-routed-paper-strategy-roster-20260821
authority_effect: future_simulation_only_until_separate_operational_release
implementation_authorization: policy_contract_development_validation_and_disabled_runtime_path
risk_approval: design_only_no_active_limit_change
execution_authorization: none
paper_expansion_permitted: none_until_separate_release_and_human_activation
live_effect: none
---

# Provisional and Multi-day Paper Design

## Owner decisions

1. Preserve the current fixed daily `tmf-foreign-options-agreement-only@0.1.0` Paper exactly as deployed for 2026-08-31. Its 0.70 Regime confidence, TWD 4,000 limit, one contract, daily flat, Context, Release and timers do not change.
2. Add a future Provisional Paper Candidate path. A frozen strategy may enter with at least eight complete historical trades when normal-cost and stress-cost results are positive, results remain positive without the largest winner, data and rules are valid, risk is frozen, and at most one evidence gap remains. Formal evidence must come from AWS Development under immutable data, evidence and Signal references. Passing this path never grants formal Qualification. The superseded Trial lane's TWD 6,000 absolute planned-loss ceiling remains the provisional day-lane ceiling; it does not change the active fixed Paper's TWD 4,000 limit.
3. The only permitted evidence gaps are 8–11 complete trades or an insufficient recent-window duration. No Edge, bad data, cost-destroyed, safety, Runtime or infrastructure failures are not provisional gaps.
4. Cash observations automatically requeue. One complete Simulation entry-to-exit trade with traceable risk, flatten and reconciliation completes the execution observation; its PnL neither proves nor disproves Edge.
5. Completed provisional candidates automatically join the Paper Strategy Roster with equal daily selection status. The roster holds at most five strategies. A full roster does not evict an existing strategy; later candidates remain FIFO until formal revalidation frees a place.
6. Revalidate each roster strategy after ten complete Paper trades or 90 calendar days, whichever comes first. Single-trade or short losing-streak rules do not remove it.
7. Each strategy freezes one Market Regime confidence threshold in the inclusive range 0.60–0.85 before backtest. Threshold changes require a new strategy version. The currently active strategy remains 0.70.
8. Add a separate future Multi-day Strategy Lane rather than removing daily flat from the current day lane.
9. Day and multi-day lanes may coexist with at most one contract per lane. Strategy-specific planned loss is frozen; the account aggregate gate is the lesser of 5% of verified equity and TWD 12,000. Unknown equity blocks new risk.
10. Weekend holding, Regime effects on held positions and roll behaviour are strategy-specific, predeclared and validated. Multi-day holding may not exceed 20 trading days.
11. Open-session protective risk is checked every 60 seconds by Deterministic Runtime, not by continuous AI judgment. Closed-session gaps may exceed planned loss and must remain disclosed.
12. A strategy may roll only when its frozen rule, liquidity, cost, contract identity and aggregate risk checks pass. Unknown evidence closes the old contract without opening the new one.
13. An opposite day signal may temporarily offset a held multi-day TMF position. This Cross-horizon Hedge Interaction is a new combined strategy requiring joint backtest and validation.
14. After the complete day session, an Investment Agent may choose restore-original-one-contract or cash. Restoration occurs no earlier than the 15:00 night open and is permitted only when the original strategy still holds, its Regime rule allows it, no stop fired, position and reconciliation are known, and aggregate Risk passes. Direction or size changes are forbidden.
15. A valid provisional candidate with a signal takes the sole day-lane slot ahead of the current fixed strategy for that day. Multiple provisional candidates are ordered FIFO; the Agent may not reorder them by historical performance.
16. Research, Paper, revalidation and Live preparation may progress automatically to Live-ready Candidate. Actual Live always requires a separate human approval naming exact strategy/version, capital, maximum loss, start/end and stop conditions. No automatic Live activation is approved.

## Hard non-effects during phased implementation

- No new schedule, Context, Paper position, Broker command, Risk Authorization or Live capability is created by policy or contract files.
- The current fixed daily Paper is not modified, paused, rebuilt or redeployed by Phase 1.
- The existing one-day Trial remains disabled and keeps its current released implementation until a later migration explicitly replaces it.
- Risk rejection, Broker as the only outlet, reconciliation, cancel, stop, flatten and Kill Switch remain non-overridable.

## Bounded impact check

- **Authority/capital:** future Simulation paths only; active Paper and Live authority unchanged.
- **Risk/Broker/Execution:** future multi-day work requires a new aggregate-risk seam, net-position ledger, day/night monitoring, roll and reconciliation implementation before any activation.
- **Strategy/Research:** provisional admission changes lifecycle semantics and requires independent validation of the frozen evidence gap.
- **Runtime/Automation:** new day/night/cross-midnight schedules require separate Operational Release and independent QA; current timers remain untouched.
- **Live:** only Live-ready preparation may be automatic. Actual Live, capital changes, higher limits and restart after major incidents require explicit human approval.

## Phased completion

1. Versioned language, policy, scope and disabled contracts with compatibility tests.
2. Provisional validation, FIFO queue, one-trade observation and five-strategy roster implementation.
3. Multi-day Portfolio/Risk state machine, verified-equity aggregate cap, ledger and open-session monitoring.
4. Weekend, Regime-held-position, roll and Cross-horizon Hedge Interaction implementation with joint backtests.
5. AWS Development replay, Milestone Verification, Operational Release and independent QA. No phase automatically enables Paper or Live.
