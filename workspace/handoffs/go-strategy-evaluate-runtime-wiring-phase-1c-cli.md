---
platform_handoff_schema_version: 2
handoff_id: go-strategy-evaluate-runtime-wiring-phase-1c-cli-20260809
supersedes:
  path:
  sha256:
  reason:
plan_id: go-strategy-evaluate-runtime-wiring-phase-1c
plan_sha256: 1cf3bf641def9334d153ba04069daca94c859b29a15522f583879c4e6687b1f3
task_id: phase-1c-quant-runtime-integration
parent_thread_id: 019fdd64-adf2-7800-8adc-d8c3c8c6ac57
child_thread_id: 019fe470-139c-7073-9cd3-8c469cb471ba
orchestration_mode: native_subagent
fanout_batch_id: go-strategy-runtime-phase-1c-cli
created_at: 2026-08-09T11:00:19+08:00
execution_surface: desktop_windows
host_id: local
project_id: 544ac81c-9bd2-4740-8adc-e04695f16be5
working_directory: C:\repos\AI Quant Lab
required_connectors: []
connector_preflight:
  status: not_required
  checked_at: 2026-08-09T11:00:19+08:00
  evidence_ref: local_repository_and_process_only
  handler_names: []
thread_reuse:
  reused_existing_thread: false
  candidate_thread_id:
  candidate_status:
  previous_handoff_status:
  previous_parent_fan_in_status:
  scope_compatible: false
  active_heartbeat: unknown
from_agent: platform-implementation
to_agent: platform-planner
status: complete
model: gpt-5.6-terra
model_alias: Terra
model_alias_status: confirmed_and_registered
skill_refs:
  - skills/platform-plan-execution/SKILL.md
  - .agents/skills/codebase-design/SKILL.md
  - .agents/skills/tdd/SKILL.md
allowed_paths:
  - cmd/quant-runtime/main.go
  - tests/runtime/cli_test.go
  - workspace/handoffs/go-strategy-evaluate-runtime-wiring-phase-1c-cli.md
write_set:
  - cmd/quant-runtime/main.go
  - tests/runtime/cli_test.go
  - workspace/handoffs/go-strategy-evaluate-runtime-wiring-phase-1c-cli.md
shared_contract_refs:
  - internal/strategyeval/
  - internal/runtimeintegration/
  - internal/runtime/
  - internal/marketdata/
  - internal/toolclient/
shared_registry_refs: []
shared_template_refs:
  - workspace/templates/platform-execution-handoff.md
changed_paths:
  - cmd/quant-runtime/main.go
  - tests/runtime/cli_test.go
  - workspace/handoffs/go-strategy-evaluate-runtime-wiring-phase-1c-cli.md
contract_refs:
  - internal/toolclient/toolclient.go: ProductionAdapter 驗證目前工作目錄為 Repository root，且固定 research dry-run evaluate。
  - internal/marketdata/marketdata.go: 唯讀 market summary adapter。
  - internal/strategyeval/adapter.go: strict evaluate identity/window/authority/evidence 與 market_manifest metadata correction。
  - internal/runtimeintegration/adapter.go: 唯讀 Market/Singal port adapter。
  - internal/runtime/replay.go: Portfolio/Risk/Execution/Reconciliation 的 sealed replay ports。
changed_files_sha256:
  - path: cmd/quant-runtime/main.go
    sha256: 9bfeb84a930f7bb9d2274546345c21bda073c908c7f84c7ce85508e768a495f4
  - path: tests/runtime/cli_test.go
    sha256: 3a058891ba1e0edd77026c48045b60726a5fae28443bd0c4931be25d4f0be69c
tests:
  - command: C:\Program Files\Go\bin\go.exe test -count=1 ./...
    status: passed
    evidence: 全部 Go package passed；CLI 黑箱測試包含既有 run regression、run-integrated strict manifest、day/night 真實 Repository 唯讀 probe、cross_midnight offline contract 與 workspace/signals tree hash 不變。
  - command: python -m unittest tools.common.tests.test_cli_contract_baseline
    status: passed
    evidence: Ran 2 tests in 5.669s; OK.
  - command: git diff --check
    status: passed
    evidence: 未報告 whitespace 或 patch-format error；僅有既有 working copy line-ending warning。
scope_drift:
  detected: false
  details: 僅修改凍結 write set 的 CLI、CLI black-box tests 與本 handoff；保留父 Thread foundation/adapters 未提交變更，未修改 go.mod/go.sum、Python/CMD、Risk/Broker/Automation/Paper/Live、workspace/data 或 workspace/signals。
parent_report_contract:
  required: true
  schema_path: workspace/templates/platform-parent-report.yaml
  gate_package: internal/orchestration
  strict_validator: DecodeAndValidateParentReport
  schema_extension: Draft202012Validator_test_only_executable
  exact_payload_osresolver_parity: required
  expected_binding_fields: [task_id, child_thread_id, fanout_batch_id, handoff_status, handoff_path, handoff_sha256]
  expected_fanout_batch_id: FanInVerification.ExpectedFanoutBatchID
  transport: native_subagent_return
  required_fields: [task_id, status, terminal_status, child_thread_id, fanout_batch_id, changed_paths, changed_files_sha256, tests, blockers, handoff_path, handoff_sha256, commit_sha, remote_sha, next_step]
blockers: []
next_step: 父 Thread 應驗證本不可變 handoff SHA、Parent Report binding、write-set conflict 與 aggregate tests，然後完成 fan-in；本 child 不 commit 或 push。
---

# 平台子 Thread 執行 Handoff

## 執行摘要

完成 `quant-runtime run-integrated` 的 offline CLI 整合。新命令只接受 strict JSON manifest，以目前工作目錄建立 `toolclient.NewProductionAdapter`，依序接上 `marketdata.NewProductionAdapter`、`strategyeval.NewAdapter` 與 `runtimeintegration.NewAdapter`，並只替換 Runtime 的 Market／Signals 唯讀 seam。

## 已完成變更

- 保留既有 `quant-runtime run --input --output` 的 command、JSON envelope 與 exit 行為。
- 新增 `run-integrated --input --output`；manifest 必填 cycle、時間、strict policy lease、TMF/TX product、和 lease allocation 一對一的 strategy id/version/definition/config，以及 replay Portfolio/Risk/Execution/Reconciliation fixture。
- manifest 路徑只接受 Repository-relative regular YAML file；strategy definition 必須精確對應 id/version 的 Library path。不可提供 Repository root、Python path、命令或任意 arguments。
- `run-integrated` envelope command 固定為 `run-integrated`；Runtime result 維持 `offline_rehearsal`、`none` 與全部風險／broker／canary flags 為 false。
- Replay adapter 先提供全部 sealed port，再只由 integration adapter 覆蓋 Market／Signals；Portfolio、Risk、Execution、Reconciliation 沒有對外開放。

## 測試與證據

`tests/runtime/cli_test.go` 的黑箱測試以 2026-07-30 TMF Repository data 和指定 day/night strategies 成功執行；cross_midnight 使用 no-trade offline contract scenario。每次真實 evaluate 前後計算 `workspace/signals` tree hash，結果不變；所有 evidence 僅寫入 test TempDir。

## 未完成事項與阻塞

無。

## 範圍偏差

無。

## 接收者下一步

父 Thread 重新讀取本 handoff、計算其 SHA-256，並依凍結 Plan 執行 strict Parent Report binding 與 fan-in。不可將本 offline rehearsal CLI 視為 Caller 切換、Automation、Paper 或 Live 啟用。

## Parent Report 契約

外部 Parent Report 的 `commit_sha` 與 `remote_sha` 均固定填基準 commit `ac4aa8a3a5c744c44657a5d1d06b6ec7c61dcc1f`；本 handoff 不記錄自身 SHA-256、父層 acknowledgement 或 fan-in 結果。
