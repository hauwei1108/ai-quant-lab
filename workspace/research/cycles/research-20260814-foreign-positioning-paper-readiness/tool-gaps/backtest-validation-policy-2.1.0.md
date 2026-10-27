---
gap_id: backtest-validation-policy-2-1-0-20260814
created_at: 2026-08-14T11:01:51+08:00
reported_by: Validation Agent
workflow: foreign-positioning-paper-readiness
step: independent historical Validation for both surviving strategies
status: resolved
resolved_at: 2026-10-21
---

# Backtest CLI does not accept the active Validation Policy

## Required CLI contract

`backtest validate` must accept the active `strategy-validation-policy` version 2.1.0 selected by `rules/active-validation-policy.yaml`, preserve its historical Validation semantics, and emit immutable `rejected`, `needs_revision`, or `validated_candidate` evidence.

## Why it blocks

The active policy is 2.1.0, and Strategy Lifecycle requires every new Validation to use that active version. The current CLI accepts only 2.0.0; it rejects a 2.1.0 Plan with `validation_policy_unsupported`.

Substituting 2.0.0 would make the result non-compliant with the active policy. Without a formal Validation result, neither strategy can become `validated_candidate` or complete a Paper-readiness assessment.

## Forbidden workaround

Do not declare the old policy active, hand-edit a Validation artifact, reuse another strategy's Validation ID, or transition lifecycle state without `backtest validate` and `strategy record-validation`.

## Suggested implementation order

1. Add explicit 2.1.0 support to the Validation CLI and tests.
2. Prove historical gate behavior is unchanged where 2.1.0 only changes Experimental Paper forward-count semantics.
3. Freeze per-strategy Plans before rerunning performance Evidence.
4. Run formal AWS Development Backtests and Validation, then record each decision through Strategy CLI.

This task does not authorize a platform change, Paper activation, orders, Automation or Live effects.

## Resolution

2026-10-21: `backtest validate` accepts `strategy-validation-policy` 2.1.0 (`workspace/decisions/2026-10-21-architecture-review-remediation.md`, B6). The CLI checks that the policy file's `historical_validation` effects are the ones its evaluator applies and binds the file's SHA-256 into the Validation record; the Experimental Paper forward-count semantics are outside `backtest validate`. The frozen Plans and AWS Development reruns listed above remain research work.
