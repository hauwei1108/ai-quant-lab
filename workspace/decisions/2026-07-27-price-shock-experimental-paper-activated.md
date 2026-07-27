---
decision_id: tmf-price-shock-experimental-paper-activated-20260727
created_at: 2026-07-27T13:38:27+08:00
owner: Validation Agent_and_Portfolio Agent
status: approved
decision_type: strategy_lifecycle_activation
impact_scan_status: completed
unresolved_items: 0
---

# TMF 價格衝擊日內反轉 Experimental Paper 啟用

## 決定

Strategy CLI 已依完整 Qualification 將`tmf-prior-day-price-shock-intraday-reversal 0.1.0`由`backtested`切換為`experimental_paper`：

- Strategy CLI Run：`1ff33b532ea544fda5223ae945d28515`
- State SHA-256：`2e24b9795e1c1c64c92e5547ac81295d8950b2c98a3429a6d7b6923a94de1ea0`
- `portfolio_eligible=true`
- `live_eligible=false`
- 真實資金：禁止

## 營運處置

生命週期資格不等於立即加入排程。由於目前缺少兩個 Backtest Run 的歷史對齊、重疊與合併帳戶風險 CLI：

- 不修改目前活動 Carry Context、Selector、Protocol 或 Automation。
- 不建立新策略 Paper Signal、Portfolio Proposal、Risk Authorization 或 Broker Event。
- 新策略維持「已取得 Experimental Paper 資格、等待多策略重疊 Tool Gate」。

## 決策影響掃描

- 掃描：`workspace/decision-impact-scans/price-shock-experimental-paper-activated-20260727.yaml`
- State、Qualification、Tool Gap、交接、198項測試、Memory Audit、Repository Audit與第二次掃描均已完成。活動排程維持不變，未處理影響項目為0；歷史多策略比較能力仍是已知且需人類批准的平台開發工作。
