---
decision_id: connector-surface-host-binding-20260808
created_at: 2026-08-08T00:03:12+08:00
owner: AI Hedge Fund Manager
status: approved
decision_type: platform_execution_surface
impact_scan_status: completed
unresolved_items: 0
authority_effect: none
investment_decision: false
risk_approval: false
execution_authorization: false
paper_expansion_permitted: false
live_effect: none
decision_source: 使用者在 Connector Surface／Host Binding 建議後明確回覆「那就做吧」
exact_human_instruction: 那就做吧
related_decisions:
  - workspace/decisions/2026-08-07-platform-plan-to-execution-model-separation.md
supersedes: null
affected_scope: Platform Workflow、Platform Plan、Execution Envelope、Handoff、Connector Preflight 與既有 Thread 重用規則
out_of_scope: Automation 狀態變更、排程建立／更新／刪除、Model Policy、Investment Mandate、Risk、Broker、Paper、Live 與交易狀態
implementation_choices:
  - choice_id: connector_surface_host_preflight
    selected_option: Connector 依賴任務必須記錄 execution_surface、host_id、project_id、required_connectors，並以本輪實際工具清單完成 live Connector Preflight
    decision_status: human_confirmed
    decision_source: 使用者批准本次 Connector Surface／Host Binding 治理規則
  - choice_id: existing_thread_reuse
    selected_option: 只重用 idle、Project／工作目錄一致、沒有 active Heartbeat 且範圍相容的既有 Thread；否則建立新的 Plan-bound 子 Thread
    decision_status: human_confirmed
    decision_source: 使用者批准本次 Connector Surface／Host Binding 治理規則
  - choice_id: mobile_surface_semantics
    selected_option: mobile_direct 不被絕對禁止，但不得推定繼承 Windows Host 的 Connector；Preflight 未通過時 fail closed
    decision_status: human_confirmed
    decision_source: 使用者批准本次 Connector Surface／Host Binding 治理規則
---

# Connector Surface／Host Binding Decision

## 結論

Connector 是否可用，不再由「這個 Thread 是不是遠端連到 Desktop」單一條件推定。凡是依賴 Connector 的工作，必須在 Plan 與 Execution Envelope 記錄 `execution_surface`、`host_id`、`project_id`、工作目錄與精確的 `required_connectors`，並在執行前完成本輪 live Connector Preflight。

## 本輪可驗證 Fact

- 本輪 Mobile direct Thread 的可呼叫 Tool inventory 未暴露 `codex_app.automation_update`。
- 唯讀 `list_threads` 找到同一 Project／工作目錄的 Windows Thread：`019fbd8a-a423-7b83-bc8e-ca5609e53a13`，工作目錄為 `C:\repos\AI Quant Lab`。
- 該 Windows Thread 的 Host ID 為 `slingshot:env_e_6a62221c5e148322905ea6961fdc4be3`；本輪沒有把這個 Host ID 視為 Connector 授權。
- `project_id` 沒有在本輪可重用的正式 live 證據中獨立呈現，必須留待實際 Connector Preflight 驗證，不得由工作目錄自行推定。
- 唯讀 `read_thread` 顯示該 Thread 的歷史紀錄曾成功呼叫 `codex_app.automation_update`，模式為 `view`。
- 該結果是歷史證據，不是本輪 live Handler 授權；目前 Host 列表也回報 `thread_list_unavailable`，所以不能據此宣稱該 Thread 現在一定可重用。

## 固定規則

1. `execution_surface` 使用 `mobile_direct`、`desktop_windows`、`remote_windows`、`cloud` 或 `unknown`。
2. `host_id`、`project_id`、工作目錄是 Fact；只有本輪 Tool inventory 與正式權限檢查通過，才形成可執行的 Connector Binding。
3. `required_connectors` 必須寫出精確 Handler，例如 `codex_app.automation_update`，不可用模糊的「Automation Connector」代替。
4. 既有 Thread 僅在 idle、沒有 active Heartbeat、Project／工作目錄一致、沒有衝突任務且 Scope 相容時才可重用。
5. Mobile direct 不被一律禁止，但不得推定繼承 Windows Host 的 Connector；Connector Preflight 不通過時使用 `handler_unavailable_failed_closed` 或 `blocked`，並停止該步驟。
6. 不得以 TOML、設定文字、聊天訊息或歷史 transcript 取代正式 Control Plane Handler；本 Decision 不授權任何排程、Paper、Live 或交易狀態變更。

## 對既有 Workflow 的影響

- 新增 Platform Plan 1.1.0：`workspace/plans/platform-plan-to-execution-model-separation-1.1.0.yaml`。
- Plan Template、Execution Handoff、Planner 與 Implementation Agent 均要求記錄 Surface／Host／Project／Required Handler、Preflight 與 Thread 重用結果。
- 既有 1.0.0 Plan 與上一輪 Impact Scan 保留為歷史版本；1.1.0 以 `supersedes` 關聯，不覆寫既有歷史雜湊。
- 這是平台治理與可稽核性變更，不是 Automation 狀態變更，也不會擴張任何投資、Risk、Broker、Paper 或 Live 權限。

## 影響掃描與限制

初次掃描：`workspace/decision-impact-scans/connector-surface-host-binding-20260808-initial.yaml`。

完成同步後的 Rescan：`workspace/decision-impact-scans/connector-surface-host-binding-20260808-rescan.yaml`。

下次真正執行 Connector-dependent 任務時，仍須對當時的 Thread 做 live Preflight；本文件的觀察報告不能取代當次檢查。
