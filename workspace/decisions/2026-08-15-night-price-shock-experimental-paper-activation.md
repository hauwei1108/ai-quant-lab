---
decision_id: night-price-shock-experimental-paper-activation-2026-08-15
created_at: 2026-08-15T16:31:53+08:00
owner: human
status: approved_for_experimental_paper_lifecycle_activation
decision_type: strategy_lifecycle_and_paper_authority
impact_scan_status: completed
decision_source: conversation_grill_and_repeated_approval
exact_human_instruction: A，其他候選策略也要正式進入 Experimental Paper
affected_scope:
  - tmf-day-price-shock-night-reversal 0.2.0 lifecycle state
  - Experimental Paper portfolio eligibility
out_of_scope:
  - Paper order submission
  - night-session automation activation
  - Live
  - deposits or risk-limit increases
---

# Night price-shock Experimental Paper activation

## 決定

使用者要求不要讓已通過標準的候選一直卡在 Paper 前，並明確要求其他合格候選也正式進入 Experimental Paper。`tmf-day-price-shock-night-reversal@0.2.0` 在目前 main 的 AWS Development 重跑、較高成本測試、帳戶風險測試、確定性 Signal Runtime 與 Paper Broker／Reconciliation 能力均通過，因此批准把它的生命週期從 `backtested` 升為 `experimental_paper`。

這個決定只代表「正式列入可做模擬觀察的策略名單」。它不會自動啟動夜盤排程、不會產生當日訊號、不會送出模擬或真實委託，也不產生 Live 資格。

## 標準沒有降低

- 策略只在 Bull × Normal/High Regime 適用；其他 Regime 必須保持現金。
- 歷史資料截至 2026-08-13 已被看過，重跑只證明可重現與可營運，不冒充新的樣本外證據。
- 不修改方向、Regime、參數、進出場、成本或失敗標準。
- 實際 Paper 運作仍必須逐次通過活動 Context、Regime、Risk、Broker 與 Reconciliation 檢查。

## 有界影響檢查

- 權限與資金：只增加 Experimental Paper 名單資格；真實資金與 Live 維持禁止。
- Risk：20 萬元帳戶、每筆最多 4,000 元、總持倉最多一口的上限不變；Risk 拒絕不可覆寫。
- Broker／Execution：本次不授予委託權、不呼叫 Broker，也不啟動排程。
- Runtime／Automation：均維持現狀；若要真的讓夜盤自動跑，必須另做 Operational Release 與排程決定。
- 回復：Validation Agent 或 Portfolio Agent 可依既有規則把策略降為 suspended／retired；不需要增加風險才能回復。
