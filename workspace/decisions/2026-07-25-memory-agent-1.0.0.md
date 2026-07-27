---
decision_id: memory-agent-1.0.0-20260725
created_at: 2026-07-25T23:20:00+08:00
owner: AI Hedge Fund Manager
status: approved
decision_type: agent_team_capability
impact_scan_status: completed
unresolved_items: 0
---

# 建立 Memory Agent 1.0.0

## 建議

在 AI 投資團隊加入 Memory Agent，負責以可驗證來源建立組織記憶索引、依知識截止時間召回相關經驗、提出待驗證教訓及檢查記憶完整性。Memory Agent 不取得市場判斷、策略選擇、資金配置、風控、策略升級或交易權。

## 證據

- 目前 Decision、Handoff、Report、Observation 與 Run 已累積大量不可變紀錄，但缺少統一的版本、截止時間、來源雜湊與召回介面。
- Research Agent 需要避免重複假設；Portfolio Agent 需要取得同商品、策略與 Regime 的歷史經驗；Review Agent 需要跨週期整理反覆出現的問題。
- 使用者於本次任務明確批准先建立 Memory Agent。

## 風險與替代方案

- 未驗證心得可能形成自我強化偏誤，因此 Memory Tool 只保存 `proposed` 教訓，不能改變 Policy、Strategy、Risk、Context 或交易權限。
- 歷史召回可能造成未來資訊洩漏，因此所有召回必須聲明含時區的 `as_of`，且不得讀取知識時間晚於截止點的來源。
- 第一版使用 Repository 的不可變 Artifact 與確定性索引，不導入向量資料庫；語意搜尋留待資料量與查詢失敗證據證明需要時再決定。

## 批准後影響

- 新增 Memory Agent、專屬 Skill、Memory Tool CLI、記憶模板與 Memory Workflow。
- 盤前、盤後及自主研究流程加入記憶召回或保存接點。
- 建立 Model Routing Policy 1.1.0，日常 Memory Agent 使用 `gpt-5.6-terra/high`；重大矛盾與治理建議升級給既有 `gpt-5.6-sol/high` Governance Review。
- 不改變資本、風險上限、策略生命週期、Broker 權限、Paper Context 或 Live 關閉狀態。

## 決策影響掃描

- 掃描紀錄：`workspace/decision-impact-scans/memory-agent-1.0.0-20260725.yaml`
- 需要同步：Rules、AGENTS、Agent、Skill、Workflow、Memory CLI、Tool Registry、Workspace、模板、Model Routing Policy、測試、Audit、Handoff與Report。
- 不需修改及理由：Investment Mandate、Risk Policy、Strategy、Paper Qualification、Protocol、Broker與現有不可變交易Evidence不受權限或內容變更。
- 受影響雜湊與Automation：Model Routing Policy及Selector需重算；既有Automation的模型與排程先核對，只有硬編碼舊Policy時才更新。
- 測試與Audit：全平台188項測試通過；Repository Audit 1,033項檢查、0項新失敗，保留4項既有Legacy揭露。
- 第二次掃描結果：補齊接收Memory的Market、Research、Portfolio、Validation、Review角色與Skill邊界，並校正盤後Memory Audit順序；Automation已核對。
- 未處理項目：0。

## 人類決定

使用者已明確要求「先建立 Memory Agent」，批准在不增加交易或風險權限的前提下建立最小可用版本。
