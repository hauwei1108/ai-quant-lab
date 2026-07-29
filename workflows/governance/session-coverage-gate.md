# Session 覆蓋 Gate

## 觸發條件

在提出或更新任何策略、Coverage、回測、Qualification、Paper／Live、Automation、排程、
Decision，或使用「完整／E2E／可用／足夠」等結論前執行。

## 步驟

1. 讀取 `rules/session-scope-integrity.md` 與已確認的 Operating Scope，列出所有
   `required` Session；驗證本次 Task Context 只被當作工作窗口，不是 Scope 替代品。
2. 建立 Session 覆蓋矩陣，至少記錄：
   - required Session；
   - 本次訊號、執行、持倉、收盤／歸零及檢討涉及的 Session；
   - 每一格的 `directly_covered`、`explicitly_not_applicable_with_route` 或 `blocked`；
   - Evidence／Context／Workflow／Tool 路徑，以及交易日與跨午夜映射。
3. 若策略使用一個 Session 的訊號在另一個 Session 執行，Coverage、Backtest 與
   Qualification 必須驗證同一明確契約及所有必要價格欄位的交集；不得分開計數後宣稱通過。
4. 將矩陣寫入 Decision Impact Scan，或寫入該工作不可變 Artifact 並由 Scan 指向它。
5. 執行 `omission_check`：任何 required Session 未處理、資料／Tool 不足、或被靜默替換時，
   建立 Tool Gap、標示 `partial`／`blocked`，停止 Candidate 登錄、Qualification、Automation
   擴張與任何增加新風險的下一步。
6. 同步完成後執行 Decision Impact 固定點重掃；只有所有 required Session 都有有效結論、
   `omission_check: passed` 且 `unresolved_items: 0`，才可宣稱 Gate 生效。

## 防呆問題

- 我是否把「本次日盤／夜盤 Context」誤當成「平台只需要日盤／夜盤」？
- 若策略在夜盤執行，觀察數是否真的含有同一契約的夜盤價格與可執行路徑？
- 我是否把 `not_applicable` 當成刪除平台 Session 的理由？
- 若另一個 required Session 尚未支援，我是否清楚標示 Tool Gap，而非把報告稱為完整？
