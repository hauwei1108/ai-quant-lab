---
report_id: connector-surface-host-binding-20260808
created_at: 2026-08-08T00:03:12+08:00
report_type: platform_connector_surface_observation
status: observed_with_live_preflight_required
decision_id: connector-surface-host-binding-20260808
---

# Connector Surface／Host Binding Observation

## 結論

Connector 的可用性必須綁定到本輪實際的 Surface、Host、Project、工作目錄與 Handler inventory。遠端連到同一台 Windows Desktop，不足以證明目前 Thread 已掛載相同 Connector。

## 唯讀證據

- 本輪 Mobile direct Thread 的工具清單沒有 `codex_app.automation_update`。
- `codex_app.list_threads` 找到同一 Project／工作目錄的 Windows Thread：`019fbd8a-a423-7b83-bc8e-ca5609e53a13`，`cwd` 為 `C:\repos\AI Quant Lab`。
- 該 Windows Thread 的 Host ID 為 `slingshot:env_e_6a62221c5e148322905ea6961fdc4be3`；本輪未將 Host ID 當作 Connector 授權。
- `project_id` 未在本輪正式 live 證據中獨立呈現，不能由工作目錄自行推定，必須留待實際 Preflight。
- `codex_app.read_thread` 顯示該 Windows Thread 的歷史紀錄曾成功執行 `codex_app.automation_update`，參數為 `mode: view`。
- 同次唯讀結果標記 Host Thread list 為 `thread_list_unavailable`；因此上述成功紀錄只能證明過去曾可用，不能證明目前 Handler 可用或 Thread 可安全重用。

## 治理處置

- Plan、Execution Envelope 與 Handoff 新增 `execution_surface`、`host_id`、`project_id`、`required_connectors`、`connector_preflight` 與 `thread_reuse`。
- Connector-dependent 任務必須在執行前進行 live Preflight；未通過即 `handler_unavailable_failed_closed`／`blocked`。
- 既有 Thread 只有在 idle、沒有 active Heartbeat、Project／工作目錄一致且 Scope 相容時才可重用。
- 不使用 TOML、聊天訊息、歷史 transcript 或非正式設定繞過 Control Plane；本次未呼叫任何 Automation state-changing Handler。

## 限制

本報告記錄觀察與治理規則，不授權排程、Paper、Live、Risk、Broker 或交易操作。下次真正執行 Connector-dependent 任務時，必須在當時的 Thread 重新檢查 Tool inventory、Surface、Host、Project、工作目錄與 Thread 狀態。
