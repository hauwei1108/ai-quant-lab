---
decision_schema_version: 1
decision_id: agent-paper-timer-status-observability-20260816
created_at: 2026-08-16T09:19:20+08:00
owner: AI Hedge Fund Manager
status: approved_in_implementation
impact_scan_status: completed
unresolved_items: 0
decision_type: operational_status_contract_extension
decision_source: 使用者在本 Task 選擇 A，批准先補上唯讀排程狀態檢查，再考慮正式 Runtime smoke
authority_effect: observability_only
investment_decision: false
risk_approval: false
execution_authorization: false
paper_expansion_permitted: false
live_effect: none
---

# Agent Paper Timer Status Observability

## Human Decision

使用者批准擴充既有 AWS `status` 唯讀結果，讓同一次檢查逐一回報以下三個 systemd timer：

- `aiql-agent-paper-session.timer`
- `aiql-agent-paper-intraday.timer`
- `aiql-agent-paper-eod.timer`

只有 timer 已載入、`UnitFileState=disabled` 且 `ActiveState=inactive` 時，才回報 `safe_paused=true`。任何缺失、讀取失敗或其他狀態都不得冒充安全暫停。

## Safety Boundary

- 沿用既有 GitHub OIDC、固定 `CloudOperationsDocument` 與 `status` action，不新增任意 Shell 或 AWS 權限。
- 狀態檢查不得執行 `start`、`stop`、`enable`、`disable` 或其他修改 systemd 的動作。
- 此變更不啟用 Agent Paper timer，不建立 Paper／Live、Risk、Broker 或 Execution 權限。
- `transaction_authority=false`、`live_effect=none` 維持不變。

## Bounded Impact Scan

- Operations：`aiql-host status` 增加三行固定格式的 Agent Paper timer 狀態。
- Runtime／Broker：不改變容器、Broker Gateway、委託、取消、Risk 或 Reconciliation 行為。
- Automation：只提高可觀察性；三個 timer 的啟用仍需後續獨立批准與 Operational QA。
- Deployment：必須經 CloudFormation 更新 Host control association，並在 AWS 以正式 `status` workflow 驗證真實輸出。
- Secrets：不讀取或輸出任何秘密值。
