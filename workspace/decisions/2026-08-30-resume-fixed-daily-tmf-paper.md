---
decision_schema_version: 1
decision_id: resume-fixed-daily-tmf-paper-20260830
date: 2026-08-30
owner: Repository Owner
status: approved_for_2026-08-31_daily_experimental_paper
decision_source: Owner explicitly selected "明天開始跑；盤前判斷，符合訊號才送模擬單，否則 cash" in this thread
decision_type: recurring_experimental_paper_resume_after_safe_pause
supersedes: []
authority_effect: restore_existing_fixed_daily_simulation_only_paper
implementation_authorization: exact_image_release_context_zero_order_rehearsal_and_timer_enablement
investment_decision: fixed_tmf_foreign_options_agreement_only_0_1_0_or_cash
risk_approval: existing_hard_limit_only_twd_4000
execution_authorization: simulation_only_after_release_and_rehearsal_pass
live_effect: none
---

# Resume Fixed Daily TMF Experimental Paper

## Owner decision

Starting on 2026-08-31, restore the existing daily Experimental Paper operation for `tmf-foreign-options-agreement-only@0.1.0`.

- The only permitted result before the opening filter is the existing fixed strategy or cash.
- It remains TMF day-session only, Simulation only, one contract maximum, maximum planned loss TWD 4,000, no intraday strategy switch, mandatory daily flat and external reconciliation.
- Live, real funds, new strategies, new products, night exposure, increased limits, Broker changes and Risk overrides remain forbidden.

## Resume safety contract

1. Bind a new exact-image Release and active Runtime Context to the currently deployed immutable Runtime image.
2. Run the existing same-Runtime zero-order rehearsal before enabling timers.
3. Confirm simulation positions are zero and all four timers are safely paused before activation.
4. Enable only the existing fixed daily Paper timers after every entry check passes. Any activation failure must return to paused and remove the active Context.
5. This Decision does not activate the separate one-day Trial queue.

## Bounded impact check

- **Authority/capital:** unchanged; Simulation only and TWD 4,000 remain hard limits.
- **Risk/Broker/Execution:** unchanged; existing Broker gateway, Risk rejection, daily flatten and reconciliation remain the only path.
- **Strategy/Context:** only the existing fixed strategy and day-session Context are allowed.
- **Automation:** restores the four existing fixed daily timers only after zero-order rehearsal; Trial timers remain disabled.
- **Live/secrets:** unchanged; Live remains stopped and no Secret source or recipient changes.

## Completion definition

The resume is complete only after the exact current image, Release, Context and fixed strategy bindings verify; zero-order rehearsal and zero-position checks pass; the four fixed daily timers are enabled for 2026-08-31; and the separate Trial timers plus Live remain disabled.
