---
name: platform-plan-execution
description: 以 Plan–Freeze–Child Execution–Verify 流程執行 AI Quant Lab 平台架構與程式變更；將 Sol 規劃與非 Sol 執行分離，並以 Handoff、契約、測試與雜湊防止範圍漂移。
---

# Platform Plan Execution Skill

## 目的

將平台任務拆成可驗證的 Plan、凍結的 Execution Envelope、子 Thread 執行與主 Thread 驗證。Skill 是程序與檢查表，不授予 Agent 新權限，也不能取代人類 Decision、Architecture Scope、Risk Tool、Broker Tool 或 Release Gate。

## 必讀

1. `AGENTS.md`
2. `rules/README.md`
3. `rules/human-decision-and-implementation-choice.md`
4. `rules/decision-change-control.md`
5. `workflows/platform/plan-to-execution-model-separation.md`
6. `workspace/context/active-task.yaml` 及其鏡像 `workspace/context/current-task.yaml`
7. 活動 Model Routing Policy 與 AI Cost Policy
8. 相關 Architecture Scope、Decision、CLI Contract 與既有 Handoff

## Model 與角色規則

- `platform-planner` 使用活動 `governance_review_agent` 路由，現行為 `gpt-5.6-sol`／high；只做規劃、比較、風險揭露與 Plan 草稿。
- `platform-implementation` 使用 Plan 明確指定的已註冊執行 Model；現行預設為 `gpt-5.6-terra`／medium。
- `Luna` 已由人類批准的versioned Plan-bound Model Policy之`platform_implementation_bounded`正式註冊，只能執行凍結Plan內契約固定、路徑有界的模組；共享Seam、Runtime、部署、Broker、Risk與遷移切換使用`platform_implementation_integrated`的Terra路由。Plan-bound Policy不得切換或覆寫投資營運的活動Selector。
- Model 輸出永遠是 Recommendation 或執行結果；不得自行取得 Architecture、投資、Risk、Broker 或 Live 權限。

## Connector Surface／Host Binding

- Connector 能力必須以 `execution_surface`、`host_id`、`project_id`、`working_directory` 與本輪實際 Tool inventory 的精確 Handler 交集判定。
- Plan 必須列出 `required_connectors`，例如 `codex_app.automation_update`；不得把「遠端連到 Windows Desktop」或 Repository 可讀取誤當成 Handler 已掛載。
- `connector_preflight` 必須在執行前 live 驗證本輪 Handler、Host、Project、工作目錄與 Thread 權限。歷史 transcript、TOML 或先前成功紀錄只能是 Fact，不能代替本輪授權。
- 既有 Thread 只有在 idle、沒有 active Heartbeat、Project／工作目錄一致且 Scope 相容時才可重用；否則使用新的 Plan-bound 子 Thread。
- Mobile Surface 不被絕對禁止，但不得推定繼承 Windows Host Connector。Preflight 失敗時使用 `handler_unavailable_failed_closed` 或 `blocked`；不得用手動 TOML、聊天文字或未核准設定繞過正式控制面。

## 主 Thread 規則

主 Thread 必須產生 `workspace/plans/<plan>.yaml`，且在 Freeze 前完成：

- Fact、Existing Contract、Recommendation、Human Decision 分類。
- `implementation_choices` inventory 與每項 decision source。
- 允許／禁止路徑、Non-goals、契約雜湊與驗收測試。
- 子任務依賴、平行化條件與 blocking edges。
- 若工作依賴 Connector，`execution_surface`、`host_id`、`project_id`、`working_directory`、`required_connectors`、Preflight 狀態與 Thread 重用政策。
- 人類決策、第一次 Impact Scan 與 `confirmation_status: confirmed`。

主 Thread 不得在子 Thread 執行期間口頭擴張 Plan；任何改變必須建立新 Plan 版本並重新 Freeze。

## 子 Thread 規則

子 Thread 開始前必須取得不可變 Execution Envelope。執行時：

1. 重新驗證 Plan、Scope、Skill、Model、Connector Surface／Host／Project／`working_directory`、Required Handler、允許路徑與 Contract SHA-256。
2. 若重用既有 Thread，驗證其 idle、無 active Heartbeat、Project／工作目錄一致且 Scope 相容；任一條件不明即不得重用。
3. 只修改 Envelope 授權的 Module 與檔案。
4. 只執行已指定的 Skill 與測試命令。
5. 發現契約、架構、Model、權限、Connector 或範圍變更時立即停止。
6. 使用 `workspace/templates/platform-execution-handoff.md` 交接，不以聊天訊息代替。

子 Thread 不得修改 Plan、Scope、Policy、Registry、歷史 Evidence 或自己的驗收結論來排除失敗。

## Handoff 最低內容

Handoff 必須包含：`plan_id`、`task_id`、父／子 Thread ID、實際 Model、Skill、Execution Surface、Host／Project／`working_directory`、Required Connector、Preflight 與 Thread 重用結果、完成與未完成檔案、測試結果、SHA-256、範圍偏差、阻塞原因及接收者下一步。

## 驗證與收尾

主 Thread 必須重新讀取子 Thread 實際檔案，執行相關測試、YAML／JSON 驗證、Contract Baseline、`report audit` 與第二次 Decision Impact Scan。涉及 Automation、Paper、Live、Risk、Broker、部署或 Release 時，另依既有 Operational Preflight 與獨立 QA Workflow；本 Skill 不得縮減那些 Gate。
