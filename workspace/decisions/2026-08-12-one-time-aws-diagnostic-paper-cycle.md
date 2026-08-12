# One-time AWS diagnostic Paper cycle

Date: 2026-08-12

Status: approved for implementation and one successful cycle

Decision source: the user approved starting the bounded automatic diagnostic cycle after the plain-language Grill.

## Decision

The AWS Operational runtime may run exactly one successful Shioaji simulation round trip through the target path:

`Codex Automation -> Agent Decision -> Go Runtime -> Risk -> Broker Tool -> Shioaji simulation -> Reconciliation -> Review`.

The cycle is operational diagnostics, not strategy Edge or Qualification evidence. It is limited to `TMFR1`, day session, one contract, `simulation=True`, no CA, and no Live effect. New exposure may start only at 08:45 Asia/Taipei and is capped by the existing TMF absolute Risk Policy: one contract and TWD 4,000 planned loss. The Runtime monitors the simulation position independently of the Agent, exits at the protective loss limit, and otherwise exits by 13:35. Completion requires an externally verified flat reconciliation and append-only SQLite review evidence.

The diagnostic submission is stored once in the canonical Operational SQLite database. A competing or changed submission fails closed. Ambiguous execution results must use Broker Status and Reconciliation before any retry. A successful flat cycle permanently expires this diagnostic authority; it does not grant recurring Paper or Live authority.

## Safety boundaries retained

- Risk rejection is immutable and cannot be overridden by the Agent or Runtime.
- Broker Tool remains the only Shioaji order outlet.
- Existing exposure or a non-TMF/unknown simulation position blocks new risk.
- Only deterministic `TMFR1` market IOC entry/exit orders with one contract are constructible.
- Live remains disabled; production account access, CA activation, deposits, and Live orders are forbidden.
- Secrets remain injected by AWS Secrets Manager and are never returned or persisted in SQLite, Repository files, or logs.
- Runtime recovery checks Status and Reconciliation before reusing either deterministic client order ID.

## Bounded impact check

- Agent: may choose Buy, Sell, or cash from current evidence; cannot choose contract, quantity, order type, Risk limit, or Live mode.
- Go Runtime: gains one durable Operational diagnostic worker and no general remote shell or arbitrary Operational Tool execution.
- Risk: the existing TMF Policy 1.3 limits now apply equally to local Paper and Shioaji simulation.
- Broker: the exact-digest host-native Gateway exposes only the existing diagnostic `simulation-instrument`, `simulation-snapshot`, `execution-submit`, `execution-status`, and `execution-reconcile` commands. It requires the fixed diagnostic Context, deterministic `diagnostic-YYYYMMDD-entry|exit` IDs, matching Authorization paths, `--confirm-simulation`, and external refresh; production confirmation, Live, cancel, change, arbitrary Paper IDs, and arbitrary paths remain unavailable.
- Secrets and isolation: Shioaji remains on the Host. The Operational container reaches it only through the private Unix socket, and Host-created compatibility artifacts use the shared non-root Runtime group so Go can reconcile and remove them after completion.
- AWS: adds only fixed submit/status host actions and an Operational worker flag. Development isolation remains unchanged.
- Automation: a single current daily Agent wake-up may submit this cycle; after successful completion, SQLite rejects every later submission.
- Evidence: runtime state, decisions, reconciliation, and review remain append-only in SQLite. Temporary Broker compatibility artifacts stay on the Operational volume only for crash recovery and are not committed.

## Completion and expiration

Implementation is not proof of completion. Completion requires an AWS Operational cycle whose final status is `completed`, `position=0`, `reconciled=true`, `execution_integrity=passed`, and `edge_qualification=UNKNOWN`. Once present, the diagnostic mode is expired and any further recurring Experimental Paper authority requires a separate strategy-qualified current Context.
