# AI Quant Lab 架構收斂規格

## Problem Statement

AI Quant Lab 的主要 CLI module 同時承擔 command dispatch、Context 與策略生命週期驗證、外部來源／session 取得、evidence 序列化、SHA-256 binding、release／QA 驗證與 fail-closed 判定。這使得 `report` 與 `ops` 的高風險 implementation 持續膨脹，也讓 market、broker、strategy、backtest 的變更容易把 domain 規則與低階 I/O 細節綁在一起。

近期 release 與 QA 變更反覆觸及相同的 report／ops code path。若繼續直接增加 command 與規則，會提高 producer drift、evidence drift、測試成本與回歸風險。使用者需要一次完整的架構收斂，保留外部使用者與治理流程可依賴的契約，並讓內部 implementation 可以被替換、測試與最終刪除舊路徑。

## Solution

建立一個以既有 CLI 與 evidence 行為為外部 seam 的 expand–migrate–contract 收斂工程：

1. 先以既有 `main(argv)`、JSON envelope、exit code 與 immutable evidence 建立獨立的 contract／golden baseline。
2. 建立小 interface、具足夠 depth 的 deterministic artifact／provenance module；各 domain 以 adapter 接入。
3. 優先遷移 report／ops 的 evidence lifecycle、runtime identity 與 release provenance，再遷移 market source、broker session、strategy／backtest execution。
4. 每批遷移維持外部 CLI 與 evidence 語意等價；新 schema 只有在語意真的改變時才版本化。
5. 所有 caller 遷移且 contract、E2E、治理驗證通過後，刪除舊 implementation，不保留未使用的雙軌路徑。

這是平台工程品質變更，不授予任何投資、Risk、Broker、Paper、Live 或 Automation 新權限，也不改變 required sessions、strategy qualification 或交易安全判定。

## User Stories

1. As a platform maintainer, I want to run the existing CLI commands with the same arguments, so that current automation and operator workflows continue to work during the refactor.
2. As a governance release manager, I want runtime identity, producer binding and SHA-256 validation to retain their existing meaning, so that historical and new release evidence remain auditable.
3. As an Operational QA agent, I want the same fail-closed results and error codes for invalid plans, receipts, paths and bindings, so that a refactor cannot silently permit a new risk path.
4. As a report consumer, I want JSON envelope, schema version and artifact lifecycle semantics to remain explicit, so that consumers can distinguish success, rejection, unknown and correction states.
5. As an operations maintainer, I want Ops and Report to share one provenance vocabulary, so that producer path, source snapshot and release binding cannot drift between implementations.
6. As a market-data maintainer, I want external market sources to be replaceable through source adapters, so that source-specific transport and normalization failures remain local.
7. As a broker-tool maintainer, I want production-read-only and simulation sessions to remain separately governed, so that test isolation cannot create a path to a real order.
8. As a strategy and backtest maintainer, I want signal-window, session and prospective-as-of semantics to remain observable at the CLI seam, so that execution refactoring does not change qualification evidence.
9. As a test author, I want tests to observe public CLI and evidence behavior rather than private functions, so that future module movement does not invalidate behavior tests.
10. As a maintainer, I want common deterministic artifact behavior to have a deep module with a small interface, so that domain modules retain locality and do not duplicate serialization and hash details.
11. As a release manager, I want old immutable evidence to remain untouched and any semantic change to receive a new schema or release binding, so that historical provenance is never rewritten.
12. As a fund manager, I want the refactor to preserve day, night and cross_midnight coverage, so that a day-only task context cannot accidentally shrink the platform scope.
13. As a security reviewer, I want no new `.env` dependency, secret persistence, production broker write or live authority, so that code organization changes remain within the existing security boundary.
14. As a repository maintainer, I want each migration slice to be independently testable and reviewable, so that a failed slice can stop without leaving an unverified operational release.
15. As a future contributor, I want the canonical module vocabulary and decisions recorded, so that new functionality enters the intended seam instead of recreating the old coupling.

## Implementation Decisions

- The public seam is the existing CLI invocation and its observable JSON, exit code and on-disk evidence behavior. Internal module names and locations are free to change.
- The first stable architectural seam is deterministic evidence/provenance. It owns shared byte snapshot, normalization, digest, immutable publication and binding semantics; domain policy remains in its domain module.
- Report and Ops are the first migration pair because they currently share runtime identity, release evidence and producer binding concerns and have the highest recent change leverage.
- Shared protocol extraction follows expand–migrate–contract. New behavior is introduced beside the old behavior, callers migrate in bounded batches, then the old implementation is removed after zero remaining callers.
- Market source acquisition uses adapters for external sources. Time/session normalization and market meaning remain in the market domain implementation.
- Broker session handling keeps production-read-only and simulation as separate adapters. Broker remains the only broker outlet, Risk rejection remains non-overridable, and no real order is sent by tests.
- Strategy/backtest extraction preserves existing strategy lifecycle, signal-window, session and prospective-as-of semantics. Architecture work cannot qualify or disqualify a strategy by itself.
- The Tools Registry remains the capability-state source. The new implementation must not become an alternate authority for release, Automation, Risk, Broker or Live state.
- Existing CLI names, arguments, envelope fields, exit/error behavior and evidence meanings are preserved unless a separately approved schema or release decision is required.
- Existing immutable evidence is never rewritten. A new producer or semantic schema receives a new versioned artifact and new SHA-256 binding.
- The implementation must preserve the confirmed operating scope: day, night and cross_midnight required sessions; current intraday context is only the task window.
- Any change that could enter Automation, Paper or Live remains subject to operational preflight, independent Operational QA, session coverage and release gates. This specification does not enable any runtime.
- No repository `.env` is created or read. Only already authorized secrets remain environment-injected, and secrets are not written to artifacts, logs or commits.

## Testing Decisions

- Tests verify behavior through the public CLI seam: command invocation, JSON envelope, exit/error behavior, and evidence verification. They do not assert private function names or module locations.
- Characterization tests and golden evidence are established before extraction. Golden expectations come from independent known-good literals or frozen historical evidence, not from recomputing the result with the implementation under test.
- The report and Ops migration is covered by runtime identity, preflight, QA artifact, release binding, immutable write and fail-closed scenarios, including correction/supersession behavior.
- Market source tests use fake FinMind, TAIFEX and Shioaji source adapters while asserting the existing normalized artifact and CLI behavior.
- Broker tests keep simulation and production-read-only fakes separate and assert that no real broker write path is reachable.
- Strategy/backtest tests assert signal-window, session mapping, prospective-as-of and portfolio/readiness outputs at the CLI seam.
- Existing CLI suites and operational-cycle E2E tests are prior art. New tests are added one vertical slice at a time using red–green–refactor; refactoring cleanup occurs only after the behavior is green.
- The full relevant test suite, YAML/JSON validation, secret scan, report audit, decision-impact rescan and release preflight are required before claiming completion. Operational readiness is not inferred from offline tests.

## Out of Scope

- Changing investment strategy rules, strategy qualification, market mandate, product scope, required sessions, capital, risk limits or execution authority.
- Enabling, creating, rescheduling, resuming or modifying Paper／Live／Canary Automation.
- Replacing the Broker Tool, overriding Risk Tool rejection, adding production broker writes or introducing a new external API path.
- Rewriting or deleting historical evidence, RC evidence, runtime receipts, QA decisions or immutable artifacts.
- Changing public CLI/evidence semantics without a separate versioned contract and governance decision.
- Solving unrelated pre-existing RC8 legacy integrity failures or untracked operational artifacts outside this architecture-convergence scope.

## Further Notes

- This repository does not currently expose a configured issue tracker in the local skill setup. The spec and ticket drafts are therefore repository-owned local artifacts under `.scratch/architecture-convergence/`; external publication remains a separate integration step if a tracker is later configured.
- The current working tree contains pre-existing untracked operational evidence. It is not part of this specification and must not be staged or deleted during implementation.
- The expected completion state is one coherent internal architecture with preserved external behavior, no obsolete duplicate implementation, and evidence-backed verification of the migration.
