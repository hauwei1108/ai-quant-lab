---
gap_id: strategy-registration-prior-regime-lag-20260814
created_at: 2026-08-14T10:59:56+08:00
reported_by: Validation Agent
workflow: foreign-positioning-paper-readiness
step: register Bull|High prior-completed-day regime specialist
status: open
---

# Missing Strategy CLI coverage-profile parity

## Required CLI contract

Strategy CLI must include the optional Candidate field `regime_attribution_lag: prior_completed_day` in the same canonical Schema v5 research-coverage profile already produced by Backtest CLI. Registration must then verify the immutable Coverage artifact without discarding or shifting the prior-day boundary.

## Why it blocks

The Candidate and Backtest Coverage correctly attribute execution-day eligibility from the prior completed TMF day. The Coverage artifact therefore contains `regime_attribution_lag: prior_completed_day`, but Strategy CLI's independently reconstructed profile omits it and rejects registration with `research_coverage_evidence_invalid`.

Without registration, the Candidate cannot transition to `backtested` or `validated_candidate`, and cannot become eligible for a later Experimental Paper activation decision.

## Forbidden workaround

Do not remove the lag field, reuse same-day Regime tags, edit immutable Coverage JSON by hand, bypass Strategy CLI, or register a different Candidate under the same version. Any such workaround could move the Regime boundary by one trading day or create mismatched Evidence.

## Suggested implementation order

1. Add the optional lag field to Strategy CLI's canonical research-coverage profile with the same validation as Backtest CLI.
2. Add a contract test proving both CLIs compute the identical profile and SHA for this Candidate.
3. Rerun Coverage from the unchanged Candidate and register through Strategy CLI.
4. Only then perform AWS Development replay, independent Validation and Paper-readiness assessment.

This task does not authorize a platform change, Paper activation, orders, Automation or Live effects.
