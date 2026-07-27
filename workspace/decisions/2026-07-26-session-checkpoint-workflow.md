---
decision_id: session-checkpoint-workflow-2026-07-26
created_at: 2026-07-26T08:50:54+08:00
owner: AI Hedge Fund Manager
status: approved
decision_type: operating_workflow
impact_scan_status: completed
unresolved_items: 0
---

# Session Checkpoint收尾制度

## 建議

將使用者的「這裡告一段落」定義為輕量Session收尾觸發詞。只有本階段出現實質狀態變化時才建立不可變Checkpoint並更新最新Selector；沒有實質變化時不建立重複文件。

## 證據

- 長Session會累積大量舊討論與中間輸出，重要決策不應只依賴聊天Context。
- Repository已有版本化Context、Decision、Handoff、Memory與Automation，可作為可驗證事實來源。
- 使用者決定先採用「同階段沿用Session、重大階段Checkpoint後再壓縮或開新Session」。

## 風險與替代方案

- Checkpoint若被誤當成投資Context，可能造成權限混用；因此固定標記`authority_effect: none`。
- 每次暫停都建立完整摘要會製造噪音；因此無實質變化時禁止建立新Checkpoint。
- `/compact`由使用者在Codex介面執行；Agent只能建議，不能宣稱已完成產品層壓縮。

## 批准後影響

- 新增Session Checkpoint規則、Workflow、模板、歷史Artifact與最新Selector。
- AGENTS.md及投資團隊Skill在開始工作時驗證最新Checkpoint，但Checkpoint只能作導航。
- Memory可索引Checkpoint來源，不能讓它取得任何投資或治理權限。
- 不修改活動Mandate、Context、Protocol、策略、風險、Broker、Automation或Live狀態。

## 決策影響掃描

- 掃描紀錄：`workspace/decision-impact-scans/session-checkpoint-workflow-20260726.yaml`
- 需要同步：7項，全部完成。
- 不需修改及理由：所有投資權限、風險與排程保持不變。
- 首份Checkpoint：`workspace/checkpoints/history/2026-07-26-session-checkpoint-001.md`，SHA-256 `d45700025be4557d7ca9b89bc16dfcbbe26a52eb7d0e6faf16364aea15466c72`。
- 最新Selector：`workspace/checkpoints/latest.yaml`，已驗證其指向及SHA-256相符。
- Automation：4項既有Automation均維持ACTIVE，排程、模型、Context與Protocol未變。
- 測試與Audit：189項Tool測試全部通過；Repository Audit通過1024項檢查、0項新失敗，保留4項既有非阻擋Legacy Gap。
- 第二次掃描結果：所有影響面已重掃，沒有新增待同步項目。
- 未處理項目：0。

## 人類決定

AI Hedge Fund Manager於2026-07-26同意先採用輕量Session Checkpoint制度。
