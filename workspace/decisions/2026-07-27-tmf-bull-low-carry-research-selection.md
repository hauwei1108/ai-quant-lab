---
decision_id: tmf-bull-low-carry-research-selection-20260727
created_at: 2026-07-27T12:44:19+08:00
owner: AI Hedge Fund Manager
status: approved
decision_type: research_candidate_selection
impact_scan_status: completed
unresolved_items: 0
---

# TMF Bull Low Carry研究候選選擇

## 決定

依使用者要求以Goal模式找出適合TMF且與現行Carry互補的新策略，事前選定：

- `tmf-bull-low-prior-day-carry-intraday 0.1.0`
- 角色：`regime_specialist`
- 適用行情：`Bull × Low`
- Engine：`tx-prior-day-carry-intraday`

現行`tmf-prior-day-carry-intraday 0.1.0`明確禁止Low波動；本候選只研究其未覆蓋的Bull Low，不改動現行Experimental Paper。

## 選擇理由

- 使用同一個已驗證的日內Engine、明確TMF契約與收盤歸零，符合20萬元一口尺度。
- `Bull × Low`在既有TMF評估期有50筆Regime觀察，但現行策略沒有曝險；本候選尚未執行任何新回測。
- 期限結構極端可能在低波動上升趨勢中反映避險與部位需求，但較小日內振幅也可能不足以支付成本，因此假設可明確否證。

## 污染與邊界

- Research Agent已看過同家族及全部TMF歷史結果，本輪只能是`prospective_required`。
- 新歷史結果不得宣稱獨立OOS，不呼叫正式`backtest validate`。
- 只有Baseline、現實成本、參數鄰域、完整性及後續全部Qualification Gate通過，才可評估Experimental Paper；本決定本身沒有Paper或Live效果。

## 研究結果

- Baseline Run：`bt-c58efc47ae9869281988`。
- 50筆適用Regime觀察、28筆完整往返，全部為空單。
- 總報酬約-9.15%、Sharpe -1.955、最大回撤約-10.37%、勝率35.71%。
- 禁止、uncertain、隔夜、到期不安全及收盤後部位曝險均為0；完整性通過，但整體優勢與方向完整性失敗。
- 依事前Plan停止成本及參數變體；策略保持`backtested`，不得進入Portfolio、Paper或Live。

## 影響掃描

- 掃描：`workspace/decision-impact-scans/tmf-bull-low-carry-research-selection-20260727.yaml`
- 第一次掃描未處理項目：7。
- 第二次掃描於2026-07-27T12:47:50+08:00完成，未處理項目：0。
- 189項Tool測試、Memory Audit 6/6及Report Audit 1,084項檢查均通過。
- 下一步需要人類決定是否批准價格衝擊日內反轉Engine的平台開發範圍。
