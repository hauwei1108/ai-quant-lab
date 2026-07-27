# Session Checkpoint治理

## 目的

Session Checkpoint只保存目前階段的導航摘要，讓同一Session壓縮後或新Session能快速找到活動事實來源。它不是投資Context、Policy、Decision、Evidence或Memory Lesson。

## 觸發

使用者說「這裡告一段落」時：

1. 檢查自上次Checkpoint後是否有實質變化。
2. 有實質變化才依Workflow建立新的不可變Checkpoint並更新`workspace/checkpoints/latest.yaml`。
3. 沒有實質變化時不建立新檔案，只回報「沒有新的Checkpoint內容」。
4. 既有Automation維持原狀；除非使用者明確要求，收尾不得暫停、刪除或修改排程。

實質變化包括：

- 新的已批准Decision或完成的決策影響掃描。
- 活動Context、Policy、Protocol、Strategy State、Tool或Automation改變。
- 新的重大Evidence、風險、異常、阻塞或人類待決事項。
- 階段目標完成或下一步起點改變。

一般問答、重複確認、無狀態變化的暫停不算實質變化。

## Artifact規則

- 歷史Checkpoint寫入`workspace/checkpoints/history/`，建立後不可覆寫。
- `workspace/checkpoints/latest.yaml`只是一個可更新Selector，必須保存路徑及SHA-256。
- Checkpoint固定聲明`authority_effect: none`、`investment_decision: false`、`risk_approval: false`、`execution_authorization: false`。
- 不得保存秘密、環境變數值、帳號、Email地址、OAuth資料或券商個資。
- Checkpoint只引用活動Artifact，不複製完整內容或創造新事實。

## 使用優先序

Checkpoint只能幫助找到目前工作位置。發生衝突時，以Risk Tool、Broker狀態、活動Rules／Context／Policy、已批准Decision及不可變Evidence為準。

## Context管理

- 同一階段可沿用同一Session。
- 完成重大階段後，先建立Checkpoint，再由使用者執行`/compact`或開新Session。
- Agent不得宣稱已代替使用者執行Codex產品層的`/compact`。

