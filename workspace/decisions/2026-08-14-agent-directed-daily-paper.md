---
decision_id: agent-directed-daily-paper-2026-08-14
created_at: 2026-08-14T00:00:00+08:00
owner: human
status: approved_for_implementation_pending_operational_release
decision_type: paper_runtime_automation_and_external_handoff
impact_scan_status: completed
unresolved_items:
  - no_strategy_is_currently_experimental_paper_eligible
  - exact_digest_operational_release_and_independent_qa_not_completed
  - formal_codex_automation_handler_unavailable_in_current_session
decision_source: conversation_grill
exact_human_instruction: 每個交易日由 Agent 盤前決策，11:00 再確認；日常 Paper 不得因 AWS SSO 卡住。
affected_scope:
  - Agent Paper schedules
  - GitHub OIDC decision handoff
  - AWS Paper runtime
  - TMF simulation Risk, Broker, reconciliation and review
out_of_scope:
  - Live
  - deposits
  - night session
  - unqualified strategies
  - US equities migration
implementation_choices:
  - weekdays_only
  - premarket_agent_selects_only_qualified_strategies_or_cash
  - one_retry_then_cash
  - intraday_agent_recheck_at_1100
  - at_most_one_intraday_strategy_switch
  - intraday_failure_flattens_existing_position
  - one_tmf_contract_maximum
  - maximum_planned_loss_twd_4000
  - end_of_day_flat_and_reconciled
  - three_consecutive_trading_days_with_at_least_one_fill_then_auto_pause
  - github_actions_oidc_handoff_without_aws_sso_or_long_lived_aws_key
  - remove_replaced_one_time_diagnostic_flow
---

# Agent-directed daily Paper

## Outcome

Replace the fixed one-time AWS diagnostic order with a bounded daily TMF Paper canary. Codex wakes the Agent before the day session and again at 11:00 Asia/Taipei. The Agent may select only an independently qualified Paper strategy or explicitly remain cash. AWS revalidates the exact strategy files, hard limits, active Task Context, Operational Release, simulation isolation, Risk result, Broker state and reconciliation before accepting exposure.

Daily operation uses the registered `ops paper-decision` CLI. That CLI dispatches a fixed GitHub Actions workflow. GitHub exchanges its short-lived OIDC token for an AWS role that can only create an object under `paper-decisions/`; it cannot read decisions, invoke SSM, deploy images, access ECR, or call the Broker. Local AWS SSO and long-lived AWS access keys are not part of the daily path.

## Daily flow

1. At 08:15 the premarket Automation wakes the Agent. A single retry runs at 08:20.
2. The Agent obtains same-day Market/Regime evidence, enumerates Paper-qualified strategies, evaluates them through registered CLIs, and explicitly chooses one strategy or cash.
3. `ops paper-decision submit` creates and transports a twenty-minute decision envelope. The envelope contains at most one contract, TWD 4,000 maximum planned loss, strategy file hashes, simulation-only status and no Broker authority.
4. At 08:30 AWS consumes at most one immutable premarket envelope. Missing, late, conflicting or invalid input means cash. AWS independently validates the strategy lifecycle and Risk before the Broker Tool can reach Shioaji simulation.
5. At 11:00 the intraday Automation rechecks the premarket thesis; a single retry runs at 11:03. It may hold, flatten, or switch once to a different qualified strategy.
6. At 11:05 AWS consumes the intraday envelope. If the Agent, data, CLI or handoff is unavailable and a position exists, AWS flattens it; if no position exists, it remains cash. A second switch is converted to flatten with no new risk.
7. At 13:25 AWS performs the independent end-of-day flatten, Status, reconciliation and Review. Unknown Broker state is never blindly resubmitted.
8. After three consecutive official trading dates with the intraday recheck, end-of-day position zero, external reconciliation and at least one Shioaji simulation fill, AWS disables the canary schedules. Cash-only days do not satisfy the fill criterion.

## Safety boundaries

- Product is TMF, day session only, quantity at most one.
- Maximum planned loss is TWD 4,000 per trade, inclusive of configured costs.
- Only `experimental_paper` or `paper` strategy versions embedded in the running exact image are eligible.
- The Agent chooses; transport, AWS and Runtime do not rank strategies or invent signals.
- Risk rejection is final. Broker Tool remains the only Shioaji outlet.
- A missing premarket decision adds no risk. A missing intraday decision removes existing risk.
- Live, production account access, CA activation, deposits and night-session exposure remain forbidden.
- Runtime decisions, Risk, orders, fills, reconciliation, switches and Review remain append-only in SQLite. Repository per-run mirrors are forbidden.

## Bounded impact check

- Authority and capital: Paper simulation only; no Live or capital-limit increase.
- Risk and Broker: existing TMF Policy 1.3 and simulation-only Host Gateway remain mandatory; new control logic may only add one qualified entry, one qualified switch, and risk-reducing exits.
- External contract: adds one GitHub OIDC role restricted to `s3:PutObject` on the Paper inbox prefix.
- Automation: replaces the retired one-time local/AWS diagnostic schedules with premarket, intraday and AWS safety schedules.
- Secrets: adds no permitted secret and no long-lived AWS key.
- Deployment: exact-digest Operational Release and independent QA are required before activation. Source completion or a push is not activation.
- Rollback: pause both Codex Automations, disable the AWS Paper timers, reconcile and flatten before returning to the previous exact Operational image.

## Completion status

Implementation may be merged while all schedules remain paused. Operational activation is forbidden until a Paper-qualified strategy exists, the exact-digest release passes independent QA, the formal Codex Automations are verified, and the AWS runtime proves the missing-intraday flatten and end-of-day reconciliation paths.
