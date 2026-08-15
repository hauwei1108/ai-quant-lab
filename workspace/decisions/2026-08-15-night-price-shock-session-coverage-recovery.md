---
decision_id: night-price-shock-session-coverage-recovery-2026-08-15
created_at: 2026-08-15T10:20:00+08:00
owner: human
status: approved_for_operational_release
decision_type: shared_cli_contract_and_strategy_requalification
decision_source: current_codex_task
exact_human_answer: 批准
---

# Same-night price-shock recovery

## Approved result

Restore the existing TMF same-night price-shock family through a new Schema v5 strategy version. A day is usable only when the completed day signal and the same trading date's night execution refer to the same explicit near contract, all required day and night prices exist, expiry is safe, and the position is flat after the night close.

The shared `backtest coverage` and `strategy register` contracts may be changed only enough to prove and enforce that intersection. Cross-session coverage remains unsupported.

## Research integrity

The old 0.1.0 history is fully known. Replaying it may check reproducibility, costs and runtime correctness, but it is not a new independent out-of-sample test. The replacement version must keep `prospective_required` and may not lower the old profitability, drawdown, trade-count, side-balance, cost or parameter-stability standards.

## Explicitly excluded

The user separately approved the cloud Runtime deployment required to make the verified code and Strategy Version available in AWS Development. Deployment must use the existing immutable-image scan, read-only Shioaji validation, automatic rollback and independent Operational QA path. It does not activate Experimental Paper, generate a signal, authorize Risk, call Broker for an order, change schedules, enable Live, or restore any authority from deleted historical files.
