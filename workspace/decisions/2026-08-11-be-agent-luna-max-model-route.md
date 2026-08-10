---
decision_schema_version: 1
decision_id: be-agent-luna-max-model-route-20260811
created_at: 2026-08-11T00:04:54+08:00
owner: AI Hedge Fund Manager
status: approved
decision_type: platform_agent_role_and_model_routing
impact_scan_status: completed
unresolved_items: 0
decision_source: 本次對話；使用者逐題確認 BE-Agent 的範圍、委派方式、停止條件、交付方式與 LUNA MAX 路由
exact_human_choices:
  - BE-Agent 只負責平台後端 DEV＋SA，不負責投資策略、Portfolio、Risk、Broker 或 Live
  - BE-Agent 是主 Session 委派的實作入口，保留既有 platform-planner 與 platform-implementation
  - BE-Agent 先檢查設計；發現問題先回報，等待主 Session 確認後才改動
  - BE-Agent 只修改工作樹、執行目標測試並結構化回報，不自行 commit、push 或開 PR
  - 後端範圍包含 Go Runtime、Python CLI、資料契約、設定／治理檔與測試
  - 需求不完整、共享 Contract／Seam、權限、部署、Runtime 或交易安全假設有問題時停止並回報
  - BE-Agent 使用 `luna` 模型與 `max` 推理強度；模型不可用時停止，不得靜默降級
authority_effect: none
investment_decision: false
risk_approval: false
execution_authorization: false
paper_expansion_permitted: false
live_effect: none
---

# BE-Agent DEV＋SA 委派角色與模型路由

## 決定

新增 `be-agent` Agent 與 `backend-agent` Skill，作為主 Session 委派平台後端工作的單一入口。它先檢查主 Session 提供的架構與 Scope，再在已批准範圍內實作；它不是投資 Agent，也不是正式交易 Runtime。

`be_agent` 路由正式加入活動 Model Routing Policy，使用 `luna`／`max`。Provider 或正式控制面無法提供該模型／推理強度時，BE-Agent 必須停止並回報；不得改用 `gpt-5.6-sol`、`gpt-5.6-terra` 或其他模型冒充完成。

## 保留的邊界

- 既有 `platform-planner` 與 `platform-implementation` 保留，仍負責重大平台規劃與已批准範圍內的局部實作治理。
- BE-Agent 不得自行批准新架構、共享 Seam、外部 Contract、資料 Migration、部署、Automation、權限、交易 Runtime 行為或模型政策變更。
- Risk Tool 拒絕、Broker 唯一出口、Paper／Live 權限、歷史不可變 Evidence、Secret 與 fail-closed 安全控制不受本決定改變。
- 本決定只改變平台開發的委派入口與該入口的模型路由，不啟用 Automation、Paper、Live 或任何投資風險。

## 驗收

- Agent、Skill、活動模型路由與本 Decision 的識別名稱一致。
- 活動政策能解析 `be_agent` 並得到 `model: luna`、`reasoning_effort: max`。
- 既有 Agent 路由保持不變。
- 新角色文件明確要求 SA 檢查、Scope fail-closed、目標測試、diff 驗證與不 commit／push。
