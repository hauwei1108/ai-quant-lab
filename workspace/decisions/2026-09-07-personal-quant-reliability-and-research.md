---
decision_schema_version: 1
decision_id: personal-quant-reliability-and-research-20260907
date: 2026-09-07
owner: Repository Owner
status: approved_for_deployment_and_bounded_paper_recovery
decision_source: Owner clarified that personal quantitative trading is the goal, selected observation-only intraday AI advice, and instructed the Agent to begin the twelve proposed improvements.
authority_effect: bounded_development_deployment_and_existing_paper_recovery
investment_decision: false
risk_approval: false
execution_authorization: false
live_effect: none
---

# Personal quant reliability and research

## Approved outcome

Improve the existing personal quantitative trading system. AI is evaluated by research usefulness and incremental results, not by the number of Agent roles. Preserve existing tools and research; do not rebuild the platform.

1. Diagnose and fix the daily Paper shutdown path and truthful completion reporting.
2. Keep strategy-defined entries, protective stops, exits and Risk/Broker constraints deterministic. Intraday AI advice is recorded for comparison and does not change positions. Premarket discretionary authority is not expanded or removed by this decision.
3. Align research disposition with existing conclusions without rewriting historical strategy or qualification evidence.
4. Preserve the trial inventory required by selection-bias analysis independently of disposable backtest files.
5. Focus further research on one or two existing leads, using frozen inputs and the existing research/qualification separation.
6. Simplify task instructions, duplicated declarations and mechanical Agent work. Measure research and AI overhead with actual usage where available.
7. Defer multi-strategy allocation, joint multi-day hedging, additional Agent roles and large model platforms.

## Scope and expected terminal state

Affected chain: task instructions and research inputs → deterministic tools and trial history → Paper day plan and decision handoff → Host/Runtime → Risk/Broker safety → SQLite/operation results → user-visible status and next scheduled day.

Develop and verify the affected code, contracts and documentation in bounded batches. A tested code change is not a successful deployment, an enabled timer is not a triggered session, and a flat cash result is not proof of a completed round trip.

Formal deployment and resumption must follow the existing release and recovery contracts and the Owner's applicable authorization. This decision itself does not clear a Recovery Gate, grant a new strategy admission, submit an order or enable Live. Existing safety reduction authority remains available.

## Deployment authorization

After reviewing the completed implementation at commit `bfb35e294cce09cd61a5521a1eed73e4efe7128c`, the Owner explicitly authorized deployment and verification followed by restoration of the previously approved fixed Paper scope. This authorizes the deployment and recovery work without another deployment-permission prompt. It does not waive required verification, resolve unknown Broker state, expand strategy or risk limits, or authorize Live.

The AWS daily Operational QA compatibility gap is tracked in GitHub issue #39. On 2026-09-08, after reviewing the original Paper decisions in Git history, the Owner approved the proposed QA routing correction and instructed work to begin: distinguish bounded repairs from new trading/risk capabilities; verify the affected safety paths with independent review; repair the existing AWS control rehearsal; and restore the approved fixed Paper scope. The authoritative repair criteria are in `rules/experimental-paper-fast-path.md`. This authorizes the bounded QA/control compatibility changes needed for that recovery, without new trading authority or a generic QA platform rebuild. Operational receipts remain in the formal AWS/GitHub controls.

## Bounded impact

- Preserve the existing fixed strategy, instrument, one-contract limit and TWD 4,000 hard planned-loss limit.
- A safety-only path must not acquire an opening-order capability or depend on unrelated Agent output.
- Runtime evidence remains append-only SQLite; new observations do not rewrite historical results.
- Code-owned serialization and state reporting must preserve exact input and release bindings.
- Research comparisons do not grant Qualification or Paper authority. Local data are only for authorized exploration; formal evidence requires the existing frozen AWS rerun.
- The durable trial summary uses a dedicated append-only SQLite file on the existing AWS Development volume. It must not open or migrate the Paper/Live trading database. Temporary local QA databases are removed after verification.
- Changes stay within the affected callers and tests. No new secret, account, data-provider, language or database authority is granted.
- Rollback uses the preceding immutable release and its matching context; it must not restore an incompatible context or hide a failed service.
