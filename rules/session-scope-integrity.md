# Session 範圍完整性鐵律

## 目的

防止 Agent 因單一日盤／夜盤 Context、可取得資料、既有 Tool、成本或方便性，靜默把已確認
Operating Scope 的必要 Session 排除。這是治理失敗，不是可接受的預設值。

## 不可覆寫規則

1. `workspace/governance/operating-scope/` 中 `confirmation_status: confirmed` 的
   `sessions.*: required` 是平台範圍的完整來源；Task Context 的 `sessions` 是本次工作
   窗口，不能覆寫、縮減或取代它。
2. 日盤、夜盤、跨午夜、閉市區間、週末與假日必須分別判斷。使用者或當前任務未主動提及
   其中一項，不等於它被排除。
3. 每次會產生投資、研究、Qualification、Automation 或「完成」結論的工作，都必須建立
   Session 覆蓋矩陣；每個 required Session 必須有下列其中一種結論：

   - `directly_covered`：本工作以正確 Session、交易日映射、資料、Workflow 與 Evidence
     直接處理。
   - `explicitly_not_applicable_with_route`：本策略不在該 Session 交易，但明確指出承擔
     該平台 Session 的策略／Workflow／後續 Gate；此標記不能改變 Operating Scope。
   - `blocked`：資料、Tool、Workflow 或權限不足；建立 Tool Gap 並停止相關升級。

4. 任一 required Session 未列出、只以空白／N/A 帶過、或以另一 Session 的資料代替時，
   `omission_check: failed`。該工作只可稱為 `partial`，不得聲稱完整、E2E、可排程、
   Candidate 合格、Paper 合格或 Live Ready。
5. 對策略 Coverage、Backtest 與 Qualification，觀察數必須是訊號 Session、執行
   Session、明確契約、所需價格欄位、交易日曆與持倉規則都同時成立的交集。日盤 Regime
   標記不構成夜盤或跨 Session 執行證據。
6. 任何人若想新增、刪除、暫停、延後或不支援某 Session，必須建立新版 Scope、說明好處／
   代價／替代方案並取得基金經理人明確確認；不得以「目前先做日盤」或 Tool 尚未支援作為
   默認決定。

## Fail-closed

- 現行 CLI 無法產生 Session 交集 Evidence 時，建立 Tool Gap；Research 不得登錄 Candidate
  或啟動完整回測，Validation／Portfolio／Execution 不得提高生命週期或風險。
- 單一日盤或夜盤 Context 的成功、離線測試通過、Scheduler 已設定，均不能證明另一個
  required Session 已被處理。
- 緊急停止新風險、取消、停損、歸零與 Kill Switch 不受本規則延遲；但不得藉此省略後續
  Scope／Session 分析或恢復新風險。
