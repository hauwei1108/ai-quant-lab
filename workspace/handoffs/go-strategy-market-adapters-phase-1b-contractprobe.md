---
platform_handoff_schema_version: 2
handoff_id: go-strategy-market-adapters-phase-1b-contractprobe-20260809
supersedes:
  path:
  sha256:
  reason:
plan_id: go-strategy-market-adapters-phase-1b
plan_sha256: 895250e69e7cde9eb800ec89063e6b18b6ee748a397ddec809f0d545644082ab
task_id: phase-1b-contractprobe
parent_thread_id: 019fdd64-adf2-7800-8adc-d8c3c8c6ac57
child_thread_id: 019fe41d-1ee0-76d3-8840-ae2d2c5735ac
orchestration_mode: native_subagent
fanout_batch_id: go-strategy-market-phase-1b-contractprobe
created_at: 2026-08-09T09:31:24+08:00
execution_surface: desktop_windows
host_id: local
project_id: 544ac81c-9bd2-4740-8adc-e04695f16be5
working_directory: 'C:\repos\AI Quant Lab'
required_connectors: []
connector_preflight:
  status: not_required
  checked_at: 2026-08-09T09:31:24+08:00
  evidence_ref: local_repository_and_fixed_process_adapter_only
  handler_names: []
thread_reuse:
  reused_existing_thread: false
  candidate_thread_id:
  candidate_status: native_spawn_actual_id_confirmed_by_parent_control_plane
  previous_handoff_status: not_applicable
  previous_parent_fan_in_status: not_applicable
  scope_compatible: true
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
  - cmd/contractprobe/
  - tests/contractprobe/
  - workspace/handoffs/go-strategy-market-adapters-phase-1b-contractprobe.md
write_set:
  - cmd/contractprobe/
  - tests/contractprobe/
  - workspace/handoffs/go-strategy-market-adapters-phase-1b-contractprobe.md
shared_contract_refs:
  - internal/toolclient/
  - internal/strategycatalog/
  - internal/marketdata/
shared_registry_refs: []
shared_template_refs:
  - workspace/templates/platform-execution-handoff.md
changed_paths:
  - cmd/contractprobe/main.go
  - cmd/contractprobe/main_test.go
  - tests/contractprobe/contractprobe_test.go
  - workspace/handoffs/go-strategy-market-adapters-phase-1b-contractprobe.md
contract_refs:
  - tools/common/CLI_PROTOCOL.md
  - internal/toolclient/toolclient.go
  - internal/strategycatalog/catalog.go
  - internal/marketdata/marketdata.go
  - internal/contract/envelope.go
  - internal/cli/json.go
changed_files_sha256:
  - path: cmd/contractprobe/main.go
    sha256: e29572f61689a34c7e7bd5a435254dfefeb79b90ee3db599f7f322c7b83783da
  - path: cmd/contractprobe/main_test.go
    sha256: 02066d533784fcb1cb50ba3b69e1bfb769366fe6988994606d21f81e7e601e7a
  - path: tests/contractprobe/contractprobe_test.go
    sha256: 9a5f448675f91656bfee2e03b3be47e13eeaad8ac604a3bed3c584ba51cacdb9
tests:
  - command: "C:\\Program Files\\Go\\bin\\go.exe test ./cmd/contractprobe ./tests/contractprobe"
    status: passed
    evidence: "公開 CLI 黑箱 seam 通過；含嚴格參數矩陣、單一 stdout JSON、真實 Repository strategy list/show 與 market status/summary、候選與生命週期分離、Taipei timestamp、crypto fallback、tracked diff 與 Python cache 不變。"
  - command: "C:\\Program Files\\Go\\bin\\go.exe test ./..."
    status: passed
    evidence: "全倉庫 Go 測試通過。"
  - command: "python -m unittest tools.common.tests.test_cli_contract_baseline"
    status: passed
    evidence: "Ran 2 tests in 5.003s; OK。"
  - command: git diff --check
    status: passed
    evidence: "無追蹤檔案 whitespace error；驗證前後 tracked diff 與 __pycache__/.pyc 清單一致。"
scope_drift:
  detected: false
  details: "只新增 contractprobe、其測試與本 Handoff；未修改依賴 modules、go.mod、go.sum、Tool、Python、CMD、Strategy、Data、Runtime、Automation、Paper、Live、Risk 或 Broker。"
parent_report_contract:
  required: true
  schema_path: workspace/templates/platform-parent-report.yaml
  gate_package: internal/orchestration
  strict_validator: DecodeAndValidateParentReport
  schema_extension: Draft202012Validator_test_only_executable
  exact_payload_osresolver_parity: required
  expected_binding_fields: [task_id, child_thread_id, fanout_batch_id, handoff_status, handoff_path, handoff_sha256]
  expected_fanout_batch_id: go-strategy-market-phase-1b-contractprobe
  transport: native_subagent_return
  required_fields: [task_id, status, terminal_status, child_thread_id, fanout_batch_id, changed_paths, changed_files_sha256, tests, blockers, handoff_path, handoff_sha256, commit_sha, remote_sha, next_step]
blockers: []
next_step: "父 Thread 重新讀取此封存 Handoff、計算 SHA-256、驗證 exact Parent Report binding 與 aggregate tests，然後執行 Phase 1b 最終 fan-in。"
---

# Phase 1b Contractprobe Handoff

## 執行摘要

已新增唯讀 `contractprobe` Go CLI。它只從目前工作目錄建立固定 `toolclient.NewProductionAdapter`，再注入既有 Strategy Catalog 與 Market Data Adapter；沒有提供任意指令或腳本入口。

公開 CLI seam：

- `contractprobe strategy list`
- `contractprobe strategy show --id <id> --version <version>`
- `contractprobe market status --product TX|TMF`
- `contractprobe market summary --product TX|TMF --session day|night|all`

所有結果均是單一 `schema_version: "1"`、`tool: "contractprobe"` envelope。成功 data 使用穩定 snake_case DTO；usage 為 exit 2，Adapter／contract 失敗為 exit 4，程序／內部失敗為 exit 6，且不輸出 stderr。

## 已完成變更

- `cmd/contractprobe/main.go`：嚴格 CLI parser、固定 Adapter 注入、typed success DTO、單一 JSON envelope、Taipei 時間與 crypto run ID。
- `cmd/contractprobe/main_test.go`：crypto entropy 與時區載入失敗的 fail-closed 格式回歸。
- `tests/contractprobe/contractprobe_test.go`：外部 CLI 黑箱參數矩陣、JSON trailing 拒絕、真實 Repository Probe 與唯讀副作用檢查。

## 測試與證據

- `C:\Program Files\Go\bin\go.exe test ./cmd/contractprobe ./tests/contractprobe`：passed。
- `C:\Program Files\Go\bin\go.exe test ./...`：passed。
- `python -m unittest tools.common.tests.test_cli_contract_baseline`：passed（2 tests）。
- `git diff --check`：passed。

## 未完成事項與阻塞

無。

## 範圍偏差

無。本 Handoff 不含自身 SHA-256，不回寫父層 acknowledgement 或 fan-in 結果。

## 接收者下一步

父 Thread 依本檔封存內容建立 exact Parent Report binding，重新驗證 hash、write set 與 aggregate tests。

## Parent Report契約

Handoff 封存後，外部 Parent Report 必須直接列出所有 `parent_report_contract.required_fields`，符合模板並由父 Thread 的完整 expected binding 驗證。

## Fan-in限制

此子 Thread 只完成 `phase-1b-contractprobe`。只有父 Thread 可以確認整個 Phase 1b 的 Handoff、write set、aggregate tests 與最終完成狀態。
