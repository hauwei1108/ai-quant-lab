# Unattended one-time AWS diagnostic Paper cycle

Date: 2026-08-13

Status: approved for implementation; activation remains fail closed until Operational Release passes

Supersedes: `workspace/decisions/2026-08-12-one-time-aws-diagnostic-paper-cycle.md` (retained in Git history only)

Decision source: the user completed a plain-language Grill and approved the final ten-point flow, then explicitly requested implementation be pushed to `main`.

## Problem being solved

The prior design discovered AWS access and health only when a local Codex Automation started. An expired local AWS SSO session therefore consumed the trading opportunity before the diagnostic could begin. It also waited for a natural strategy signal even though the purpose was to verify the deployed Paper execution path, making completion time unpredictable.

The diagnostic must prove that the AWS service can safely perform one Shioaji simulation round trip. It must not depend on a human being present, a local AWS login, or a strategy signal.

## Decision

AWS owns the one-time diagnostic schedule and health checks. The Host watchdog checks and repairs the Operational Runtime every five minutes. At 08:45 Asia/Taipei on weekdays, an AWS systemd timer performs one final watchdog check and invokes the bounded diagnostic CLI inside the Operational deployment. The CLI verifies the official TAIFEX calendar and refuses weekends, holidays, unknown years, late starts, Recovery Gate, unhealthy Runtime, or changed authority.

Deployment installs this timer disabled. It may be enabled only by a later, explicit human activation decision after an exact-digest Operational Release, an active unexpired diagnostic Paper Task Context, formal schedule claim and new-risk gates, and independent Operational QA all pass. Implementation or a push to `main` is not activation.

The activation Task Context must hash-bind the formal Start Ledger, new-risk Automation Gate, control-plane confirmation, exact Operational Release, running image digest, this Decision, and the Definition. The Runtime creates one unique release/cycle/schedule claim before submission. Only the same verified Buy/Sell/Review completion transaction may close that claim; a missing or competing claim fails closed.

Before any Shioaji call, the Runtime uses mock data to rehearse the same public Risk and cycle interface. The rehearsal must produce exactly `Buy Open`, `Sell Close`, verified reconciliation, position zero, `broker_effect=none`, and `live_effect=none`. A failed rehearsal means cash and no Shioaji submission.

After a successful rehearsal, the Runtime creates a fixed system diagnostic request: `TMFR1`, day session, one contract, Buy to open and immediate Sell to close, market IOC, Shioaji `simulation=True`, no CA, no account query, maximum planned loss TWD 4,000, and no strategy signal. The diagnostic identity exists only to satisfy the immutable Risk contract; it is not a strategy, does not use the Strategy Library, and creates no Edge or Qualification evidence.

The Go Runtime alone performs Risk, Broker Tool execution, Status, Reconciliation, immediate flattening, and append-only SQLite review. Entry or exit submission intent is recorded before the Broker call. If a submission result is unknown, recovery may only query Status and Reconciliation; it cannot resend the order. Safety recovery and flattening take priority over notification or scheduling.

Every attempt produces one deidentified email attempt through the existing AWS SNS alert topic with one of four outcomes: `cash_no_submission`, `failed_closed`, `submitted_runtime_owns_cycle`, or `completed_transaction_safe_edge_unknown`. No account, credential, order identifier, or secret is included. An ambiguous notification result is not blindly retried; its temporary Host outbox remains for investigation.

If a weekday attempt does not submit because the date is closed or preflight fails, the timer tries again on the next weekday and the calendar still decides whether trading is allowed. Exactly one completed, flat, externally reconciled round trip permanently expires the authority and disables the diagnostic timer. Ongoing Paper requires a separate future human decision.

## Safety boundaries retained

- Live, deposits, production account queries, CA activation, arbitrary Broker commands, direct Shioaji access, and bypassing Risk remain forbidden.
- Broker Tool remains the only Shioaji order outlet.
- Risk rejection remains immutable.
- Only `TMFR1`, one contract, day session, Buy Open then Sell Close, MKT IOC, and simulation mode are constructible.
- Pre-existing or unknown exposure blocks new risk.
- Unknown Broker submission outcomes use Status and Reconciliation and are never blindly resent.
- The canonical Operational SQLite database is append-only and is the authority for diagnostic state and permanent expiration.
- Mock rehearsal never calls Shioaji and cannot count as the successful cycle.
- Email content is fixed and deidentified; notification failure cannot cause another trade.
- Live remains disabled and this diagnostic produces no strategy Edge claim.

## Bounded impact check

- Agent: no longer supplies an investment direction or needs AWS credentials for this diagnostic.
- Runtime: gains a fixed scheduled diagnostic preparation command and an in-memory rehearsal; no arbitrary remote execution is added.
- Risk: continues to enforce TMF Policy 1.3 and the TWD 4,000 absolute planned-loss cap.
- Broker: keeps deterministic `diagnostic-YYYYMMDD-entry|exit` identifiers and the existing simulation-only Host Gateway commands.
- AWS: adds a weekday systemd timer, a final watchdog precheck, least-privilege SNS publish to the existing alert topic, and a temporary deidentified notification outbox.
- Codex Automation: the replaced local SSO-dependent automation is paused and must not be used as an execution path.
- Evidence: rehearsal results are non-authoritative test output; actual decisions, Risk, Broker, reconciliation, and Review remain in SQLite.

## Completion and expiration

Success requires all of the following from the actual Shioaji simulation cycle:

- mock rehearsal passed before submission;
- one Buy Open and one Sell Close were externally verified;
- final `position=0`;
- `reconciled=true`;
- `execution_integrity=passed`;
- append-only Review is present;
- `edge_qualification=UNKNOWN`;
- the result email was attempted without exposing sensitive data.

Once SQLite contains that completion, no later diagnostic submission is allowed. Notification failure may remain pending but cannot reopen transaction authority or repeat the trade.
