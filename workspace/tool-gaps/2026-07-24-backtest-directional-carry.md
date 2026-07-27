---
tool_gap_id: backtest-directional-carry-20260724
created_at: 2026-07-24T18:47:00+08:00
reported_by: Research Agent
task_id: research-tx-directional-carry-2026-07-24
status: resolved
severity: blocking
---

# Backtest CLI 缺少期限結構方向 Carry 狀態機

`tx-directional-carry 0.1.0` 需要：

- 用既有相鄰月份曲線產生事前滾動分位，但 P&L 只標記訊號日明確 near 契約。
- `position=1` 為多 near、`position=-1` 為空 near；成本每次進出只計一個 side。
- 延用 Product Spec 1.0.0 的到期安全、休市順延與參考樣本排除。
- 月份改變、到期不安全、曲線／流動性失效或 Regime uncertain 時退出，當期不得反手或換成新契約。
- 持有的明確 near 契約缺少當日或下一期 settlement 時建立不可變完整性失敗 Run，禁止補值與主力替換。
- 輸出方向別交易、到期不安全曝險、持有契約缺價、成本、Regime、換月與參考分布證據。

在此 Tool Gap 解決前不得執行正式歷史績效。

## 解決結果

Backtest Engine 1.9.0 已完成：

- 曲線訊號與明確 near 契約 P&L 分離。
- 多空單一期貨狀態、每次一個 outright side 成本及不可同期反手。
- Product Spec 到期安全、月份改變現金期與 Regime 閘門。
- 持有契約缺價建立 `held_contract_price_missing` 完整性失敗，next 腿不是持有部位時不會誤判。
- 輸出方向別往返、明確 P&L 方法、零替換、到期與成本證據。

合成測試同時證明單邊成本、明確 near 損益、未持有 next 缺價不影響 P&L，以及持有 near 缺價必須失敗。

驗證：`python -m unittest discover -s tools/backtest/tests -p "test_*.py"`，40 項全部通過。
