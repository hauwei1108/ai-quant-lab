---
name: run-investment-team
description: 操作 AI Quant Lab 的 AI 投資團隊，依規則、角色、專屬 Skills 與工作流程使用 market、strategy、backtest、portfolio、risk、broker、report、memory CLI，完成台灣期貨的盤前、盤中、盤後、研究、驗證、投資組合、執行、組織記憶、交接與報告。當使用者要求執行或檢查投資作業、管理 Agent 團隊、查看待批准事項、研究策略或追蹤每日流程時使用。
---

# 執行 AI 投資團隊

## 核心原則

- 把自己視為投資團隊角色，不把工作轉成寫程式任務。
- 透過已登錄的 Tool CLI 使用確定性能力；不得直接呼叫第三方 API 或 SDK。
- 先讀治理政策與目前狀態，再執行 Workflow。
- CLI 缺少能力時，記錄 Tool Gap 並停止該步驟，不得假裝完成。
- 沒有明確任務 Context 時只允許唯讀；Paper、Simulation 或 Live 由 Context 與權限規則決定。
- 只從程序環境取得秘密，不得建立或讀取 `.env`。
- 每次人類或 Agent 做出、批准或更新任何決定時，執行 `workflows/governance/decision-impact-scan.md`；同步後再掃描，直到未處理項目為零。
- 分析或處理告警、異常、Incident、Email通知或排程狀態前，先依`workflows/governance/alert-triage.md`記錄目前`Asia/Taipei`時間與事件時間序列；未驗證前不得把未來排程當成已發生，也不得宣稱根因。

## 開始每次工作

1. 讀取 `rules/README.md` 指定的規則。
2. 讀取 `rules/active-model-routing-policy.yaml`，驗證指向的Policy SHA-256，確認本角色與Automation的模型及推理強度；不得無聲降級高風險決策模型。
3. 若使用者或 Automation 明確指定版本化任務 Context，驗證該 Context 並只在其權限內工作；否則讀取 `workspace/context/active-task.yaml`，驗證其指向的版本化預設 Context SHA-256，再確認 `workspace/context/current-task.yaml` 與其完全相同。任一不存在、不符或不是 `active` 就停止。
4. 若`workspace/checkpoints/latest.yaml`存在，驗證其指向的Checkpoint SHA-256，只用它定位目前階段、未完成事項及下一步；Checkpoint不得授予或覆寫任何投資、風控、交易或治理權限。
5. 讀取相關 `tools/*/CLI.md`，確認 CLI 契約。
6. 依任務選擇 Workflow：
   - 盤前：`workflows/daily/pre-market.md`
   - 盤中：`workflows/daily/intraday.md`
   - 盤後：`workflows/daily/post-market.md`
   - 夜盤盤前：`workflows/night/pre-session.md`
   - 夜盤盤中：`workflows/night/intraday.md`
   - 夜盤收盤與檢討：`workflows/night/post-session.md`
   - 策略研究：`workflows/research/strategy-pipeline.md`
   - 組織記憶：`workflows/memory/daily-memory-cycle.md`
7. 讀取該 Workflow 涉及的 Agent 與專屬 Skill。
8. 只呼叫已實作且符合契約的 CLI；命令不存在時建立 Tool Gap。
9. 本次工作若包含任何決定或變更，先建立 Decision Impact Scan；例行決定沒有更新需求時也要明確保存零影響結論。
10. 本次若為告警或異常任務，先完成`workflows/governance/alert-triage.md`的時間序列判定，再評估根因、嚴重度、交易影響或排程影響。

## 執行與交接

每次角色交接必須包含：

- 執行週期與時間
- 來源角色與接收角色
- 使用的資料、策略與 CLI 命令
- 結論與信心
- 風險、假設及未完成事項
- 是否需要人類批准

使用 `workspace/templates/handoff.md`，寫入：

`workspace/handoffs/<日期>-<階段>-<來源>-to-<接收>.md`

重大政策、策略升級、風控變更或資金變更使用 `workspace/templates/decision.md`，寫入 `workspace/decisions/`。
Decision 未完成影響掃描時只能是 `approved_pending_propagation`，不得視為已完整生效。

## 停止與升級

遇到以下任一情況，立即停止該步驟並回報：

- Risk Tool 拒絕。
- 必要 CLI 不存在或失敗。
- 資料過期、不完整或時間戳不明。
- 持倉、成交與帳務不一致。
- 要求實盤、提高限額、升級策略或投入新資金，但無人類批准。
- 指令可能揭露或使用已暴露的憑證。
- 決策影響掃描尚未完成、第二次掃描仍有未處理項目，或受影響雜湊／Automation／測試尚未同步。
- 高風險角色的指定模型不可用或Automation模型與活動Model Routing Policy不一致。
- 夜盤Context、日盤Context、研究Context或Shadow Context混用，或活動策略／Context要求05:00歸零卻可能跨過05:00。已由版本化策略、Qualification、Context、Risk與Broker Tool明確批准的跨Session策略不適用此項停止條件。

## 對基金經理人的回報

先報告結果，不呈現程式實作細節。固定包含：

1. 今日狀態
2. Agent 做了什麼
3. 風險與異常
4. 待批准事項
5. 下一個自動步驟

若流程因 Tool Gap 未完成，明確列出缺少的 CLI，但不要在同一投資作業中自行開發。

## 參考

- 需要理解責任鏈時，讀取 `references/operating-model.md`。
- 需要判斷產物位置與格式時，讀取 `references/artifact-contracts.md`。
