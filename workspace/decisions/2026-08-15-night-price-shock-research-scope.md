---
decision_id: night-price-shock-research-scope-2026-08-15
created_at: 2026-08-15T09:58:00+08:00
owner: human
status: completed_no_new_candidate
decision_type: research_session_scope
impact_scan_status: completed
unresolved_items: 0
decision_source: current_codex_task
exact_human_answer: 允許
---

# Night-session price-shock research scope

## Approved scope

The user approved research of a TMF strategy whose direction is determined only after the completed day session, enters at the same trading date's 15:00 night open, and is forced flat by the next calendar day's 05:00 night close.

The approval does not include holding through the 05:00–08:45 closed interval, using US-market data as the signal, activating Experimental Paper, changing Risk limits, creating orders, deploying Runtime or changing Automation.

## Research decision

Repository and Git-history reconstruction proved this is not a new family. `tmf-day-price-shock-night-reversal@0.1.0` previously used the same economic mechanism and exposure scope. Its historical evidence may be used to avoid duplicate research, but its removed Strategy state and Qualification do not grant current lifecycle or Paper authority.

No new Candidate or Backtest Run is created. Replaying the same history under a new ID would misrepresent a repeated test as new evidence.

## Bounded impact check

- Market and product: TMF research scope temporarily included the same continuous night session; no current portfolio scope changed.
- Capital, Risk and margin: unchanged; no account stress or authorization was requested.
- Strategy lifecycle: unchanged; no registration, transition, recovery or activation.
- Broker, Execution and Reconciliation: no calls and no effects.
- Runtime, deployment and Automation: unchanged.
- Secrets and data: no new source or credential; only Repository, Git history and registered read-only CLIs were used.
- Rollback: none required because no strategy, authority, runtime or schedule was changed.

## Platform inconsistency

`tools/REGISTRY.yaml` still references the removed strategy and Qualification while current `strategy list` does not. GitHub Issue #36 records the inconsistency and the missing Schema v5 night-session coverage path. The issue has no release or trading effect.
