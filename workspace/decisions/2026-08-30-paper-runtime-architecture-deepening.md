---
decision_schema_version: 1
decision_id: paper-runtime-architecture-deepening-20260830
date: 2026-08-30
owner: Repository Owner
status: approved_for_development_and_milestone_verification
decision_source: Owner approved all five architecture-review directions after plain-language grill-me discussion in this thread
decision_type: shared_paper_runtime_seam_and_host_implementation_direction
supersedes: []
authority_effect: internal_structure_only
implementation_authorization: paper_day_timer_truth_control_command_release_freeze_execution_context_and_host_renderer
investment_decision: false
risk_approval: false
execution_authorization: false
paper_expansion_permitted: false
live_effect: none
---

# Paper Runtime Architecture Deepening

## Owner decision

The Owner approved all five architecture improvements identified in the 2026-08-30 review:

1. The approved Paper-day Plan becomes the only source for timer time, unit, timeout and action declarations. The Host renders that approved declaration; it must not maintain a competing Trial schedule.
2. Trial Release create, binding, verification and freeze become a focused deep Module. It owns canonical materialization and evidence binding.
3. Each control purpose receives a strict internal ControlCommand Module. The existing external operation names and caller usage remain unchanged.
4. ExecutionContext exposes the meaning normal Runtime callers need, so Trial distinctions do not leak through normal runtime paths. Independent Runtime, Risk and Host rejection checks remain separate.
5. The Host install renderer becomes separate from unrelated logging and dashboard installation work. Its observable rendered result becomes the test surface.

## Hard preservation rules

- Existing external operation names and caller usage remain unchanged.
- No strategy, product, session, Risk limit, Broker behaviour, order behaviour, Paper authority or Live authority changes.
- The currently paused fixed daily Paper remains paused throughout Development and Milestone Verification.
- Development uses local tests and AWS Development only. No new Paper or Live is enabled by this decision.
- Security checks may be projected from one approved declaration, but Runtime, Risk and Host each retain independent fail-closed validation.

## Bounded impact check

- **Authority and capital:** unchanged; no context activation, order, Risk authorization or funding path is added.
- **Risk, Broker, Execution and reconciliation:** their rejection rules remain separate. The change only removes duplicated declarations and leaked mode selection from callers.
- **Direct callers:** `internal/paperday`, `internal/agentpaper`, `internal/agentpaperexecution`, `cmd/quant-cloud-runtime`, the Host control script, `tools/ops`, `tools/report`, Cloud Operations and their direct tests.
- **Deployment and rollback:** each milestone runs targeted tests first. Any changed Runtime/Host image uses the existing immutable-image release and leaves Paper timers paused.
- **Secrets and notifications:** no secret source, recipient, token, Broker socket or notification payload changes.

## Completion definition

Completion requires all five internal improvements to be implemented without changing external operation names; targeted tests and milestone verification pass; the released Host can render the approved timer declaration; all Trial control actions remain fail-closed; and final AWS checks prove Paper is paused, simulation positions are zero and Live is unchanged.
