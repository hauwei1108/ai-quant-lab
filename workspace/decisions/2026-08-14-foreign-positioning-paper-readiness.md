---
decision_id: foreign-positioning-paper-readiness-2026-08-14
created_at: 2026-08-14T10:56:57+08:00
owner: human
status: approved_for_qualification_without_activation
decision_type: strategy_lifecycle_and_paper_readiness
impact_scan_status: completed
unresolved_items:
  - independent_validation_not_completed
  - bull_high_signal_runtime_is_research_only
  - agent_paper_canary_operational_release_remains_pending
decision_source: conversation_grill
exact_human_instruction: Put both surviving strategies into a state that can enter Paper, but do not activate Paper; then continue researching other strategies.
affected_scope:
  - tmf-foreign-options-agreement-only 0.1.0
  - tmf-foreign-options-bull-high-short 0.1.0
  - strategy registration and validation evidence
  - account-risk and Paper-readiness assessment
out_of_scope:
  - Experimental Paper activation
  - Paper Signal generation or simulated orders
  - Automation activation
  - Operational deployment
  - Live, deposits, or real broker orders
implementation_choices:
  - preserve every frozen strategy rule, parameter, regime, cost, entry, stop and exit
  - use AWS Development only for formal Qualification Backtest Evidence
  - allow validated_candidate transition only after independent Validation passes
  - record Tool Gaps and fail closed instead of bypassing unsupported Signal Runtime
  - keep the existing Agent Paper canary pending and unchanged
---

# Foreign-positioning strategies Paper readiness

## Outcome

Prepare independent Validation, account-risk and Paper-readiness evidence for the two surviving TMF foreign-positioning strategies. Stop before `strategy activate-experimental`; no strategy becomes portfolio eligible and no simulated order may be created by this task.

## Evidence and trade-off

The registered parent strategy has an AWS Development execution-parity replay and deterministic Signal Runtime, but its historical result is sparse and severely concentrated in one winner. The Bull|High specialist has promising post-selected historical characterization, but its current Signal path deliberately rejects the research-only Regime Gate. Neither limitation may be hidden or relaxed to force Qualification.

The selected approach avoids waiting for profitable pre-Paper trades while preserving all historical, cost, integrity, Runtime and account-risk gates. Experimental Paper remains a separate future activation decision.

## Bounded impact check

- Authority and capital: lifecycle evidence preparation only; Paper and Live remain disabled.
- Risk and Broker: no authorization, proposal, order, cancellation or account mutation.
- Strategy behavior: no signal, direction, regime, parameter, cost, entry, stop or exit change.
- Context and policy: a dedicated Research Context authorizes registration, Backtest, Validation and readiness assessment only.
- Runtime and deployment: unchanged; unsupported capability becomes a Tool Gap.
- Automation: existing canary schedules and Operational Release status remain unchanged.
- Secrets and data: no new secret, credential or external provider contract.

## Human decision

The user selected option A: prepare both strategies for a later Experimental Paper activation decision, do not activate Paper now, and continue unrelated strategy research after this bounded qualification task.
