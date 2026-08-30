---
decision_schema_version: 1
decision_id: use-new-runtime-for-20260831-fixed-paper-20260830
date: 2026-08-30
owner: Repository Owner
status: approved_for_immediate_fixed_paper_release
decision_source: Owner selected option B and explicitly required tomorrow Paper to use the new version
decision_type: experimental_paper_runtime_image_replacement
overrides_for_release_only:
  - provisional-and-multi-day-paper-design-20260830:current_fixed_paper_no_redeploy
authority_effect: replace_exact_image_for_existing_fixed_simulation_paper
risk_approval: unchanged_twd_4000_one_contract_day_flat
execution_authorization: existing_fixed_simulation_strategy_only
paper_expansion_permitted: false
live_effect: none
---

# Use New Runtime for the 2026-08-31 Fixed Paper

## Owner decision

The Repository Owner explicitly chose to replace the current Paper image before the 2026-08-31 session and require that session to use the newly built exact image.

The release must preserve all active trading semantics:

- strategy `tmf-foreign-options-agreement-only@0.1.0` only;
- TMF day session only, Simulation only and daily flat;
- one contract maximum and TWD 4,000 maximum planned loss;
- fixed strategy selection and Regime confidence threshold 0.70;
- no provisional candidate, strategy roster, multi-day lane, weekend hold, roll or cross-horizon hedge activation;
- no Risk rejection override, Broker bypass, real funds or Live capability.

## Required sequence

1. Safely pause the old Paper timers and verify zero Simulation positions before replacement.
2. Build the exact ARM64 image from the committed main SHA, scan the ARM64 child, and reject any Critical or High finding.
3. Validate Shioaji production read-only, Development health, Paper health, Host Broker digest parity and Live stopped.
4. Create a new fixed daily Paper Release bound to that exact digest; do not amend historical activated evidence.
5. Run the same-Runtime zero-order rehearsal, install the exact fixed Context and reactivate all four daily timers.
6. Verify the final fixed strategy, limits, digest, timers, Paper health, zero pre-session position and Live stopped.

Failure before activation leaves the Paper safely paused. Release failure keeps or rolls back to the previous healthy digest; rollback uncertainty creates a Recovery Gate and no new risk.
