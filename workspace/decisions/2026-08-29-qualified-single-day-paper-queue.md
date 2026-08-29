---
decision_schema_version: 1
decision_id: qualified-single-day-paper-queue-20260829
date: 2026-08-29
owner: Repository Owner
status: approved_for_implementation_disabled_until_release
decision_source: Owner grill-me decisions in this thread
decision_type: paper_admission_automation_and_absolute_risk_limit_change
supersedes: []
authority_effect: future_qualified_single_day_experimental_paper_only
implementation_authorization: bounded_queue_risk_policy_runtime_automation_and_qa
risk_approval: simulation_only_absolute_planned_loss_cap_increase_to_6000_twd
execution_authorization: none_until_release_passes_and_a_qualified_strategy_is_admitted
live_effect: none
---

# Qualified Single-Day Experimental Paper Queue

## Owner decision

1. Strategy qualification standards do not change. A strategy may enter this queue only after the existing full historical gates: successful frozen backtest, evidence integrity, realistic cost resilience, actual-product account-risk check, deterministic Signal Runtime, and Paper Broker/Reconciliation availability.
2. A qualified strategy is automatically scheduled for exactly one next eligible TMF day-session Experimental Paper trial. No per-strategy human approval is needed.
3. At most one queued strategy may run on a trading day. Additional eligible strategies wait in deterministic qualification-time order; no Agent chooses among them.
4. Each trial remains Simulation only, one contract maximum, day-session only, forced flat at close, with Live and real funds closed.
5. Each strategy uses its frozen protective stop. Its planned loss including the frozen stress-cost allowance must not exceed TWD 6,000. The new absolute cap is not permission to widen a strategy stop after validation.
6. A normal Paper loss, including a correctly enforced protective stop, is an observation only. It neither rejects nor promotes the strategy. Only data, Risk, Broker, order, flatness, reconciliation, SQLite or safety-terminal failure pauses the affected queue.
7. The current fixed daily `tmf-foreign-options-agreement-only@0.1.0` Paper operation remains unchanged at TWD 4,000 and retains its existing schedules, Context and Release.
8. No strategy is activated by this Decision. The queue is initially disabled. A future strategy can be admitted only after the new full Release and independent QA pass.

## Explicitly rejected alternatives

- No historical qualification / direct Paper from a merely positive backtest.
- Paper PnL as an automatic short-sample rejection rule.
- More than one strategy or contract per trading day.
- Agent-selected same-day competition among queued strategies.
- Live, real funds, new asset classes, night exposure, changed Broker semantics or a bypass of Risk rejection.

## Completion definition

The implementation is complete only when a disabled queue can deterministically admit one qualifying strategy, calculate its capped per-strategy risk, reserve exactly one next eligible day, produce a one-day Context and safe-paused timers, and fail closed on every unavailable or inconsistent dependency. No trial is enabled as part of implementation.
