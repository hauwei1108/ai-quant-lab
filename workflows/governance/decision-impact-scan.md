# 決策影響掃描 Workflow

## 觸發條件

任何架構、里程碑或營運決定、Decision 更新、政策／Context／策略／風控／資金／商品／外部Tool契約／Workflow／Automation／通知變更，
以及語言、Runtime、資料庫、Framework、部署、Module／Interface／Seam／Adapter、遷移策略等
implementation choice 的選擇或變更，以及例行 Market、Portfolio、Validation、Execution、Review決定。

已批准Scope與Frozen Plan內的`development`局部實作不逐步執行本Workflow；依`rules/platform-development-verification-stages.md`做範圍差異檢查，並在`milestone_verification`集中觸發本Workflow。任何外部Contract、共享Seam、權限或營運狀態變更不得使用此例外。

## 步驟

1. 記錄決定ID、觸發來源、時間、決定內容及是否增加風險或權限；若涉及 implementation choice，另記錄
   `decision_provenance`、精確人類選項與適用範圍。
2. 讀取 `rules/decision-change-control.md` 與`rules/human-decision-and-implementation-choice.md`，
   使用 `workspace/templates/decision-impact-scan.yaml`逐項掃描。
3. 使用Repository搜尋及現有CLI證據，列出直接、間接與無影響項目；不得只搜尋同名文字。現有程式只能作為
   Fact，不能在掃描中被升格為人類授權。
4. 對每個受影響項目指定處置：更新、新版本、重新計算SHA-256、更新Automation、增加測試、建立Tool Gap或明確不需修改。
5. 完成允許範圍內的同步。不可變Artifact一律建立新版本，不覆寫歷史。
6. 在Milestone Verification執行完整相關測試、YAML／JSON驗證與`report audit`；Operational Release再加上全部營運Gate。
7. 重新從第2步掃描一次。若發現新項目，回到第4步，直到`unresolved_items: 0`；未具人類來源的 implementation choice
   不得被標記為已完成，只能維持`pending_human_decision`或`blocked`。
8. 將掃描結果寫入Decision、Handoff或該例行決策Artifact，並回報同步項目、未處理缺口與下一步。

## 例行決定

Market Regime、cash、下單、拒絕、停損、Validation及Live Readiness都屬決定。通常不需要修改平台，但Artifact仍須記錄：

- 已掃描的Context、Policy、Strategy、持倉與Workflow。
- `updates_required: []`或具體更新清單。
- 是否產生新風險、權限、雜湊或排程影響。
- 第二次掃描結果。

## 停止條件

- 受影響項目無法確定。
- 必要CLI、測試或Automation更新能力缺失。
- 新舊Context、Policy、Protocol或SHA-256不一致。
- 第二次掃描仍有未處理項目。

遇到停止條件，Decision只能維持`pending`、`approved_pending_propagation`或`blocked`；不得開始新風險。

## Session 範圍必掃 Gate

每次掃描必須依`workflows/governance/session-coverage-gate.md`完成 `session_scope_check`：引用已確認的
Operating Scope、列出 required Session 與本次 Task Context 的 Session，並為每個 required
Session 建立覆蓋矩陣。Task Context 不得被用來覆寫 Scope。

若矩陣遺漏任何 required Session、以日盤資料充當夜盤／跨 Session 證據，或把
`not_applicable` 當成移除平台能力，`omission_check` 必須為 `failed`；Scan 保持
`in_progress` 或 `blocked`，不得聲稱 Decision 已完整生效。
