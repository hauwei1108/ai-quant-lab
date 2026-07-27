---
tool_gap_id: backtest-expiry-safe-carry-20260724
created_at: 2026-07-24T18:29:00+08:00
reported_by: Research Agent
task_id: research-tx-term-structure-carry-0.2.0-2026-07-24
status: resolved
severity: blocking
---

# Backtest CLI 缺少版本化到期安全狀態

0.2.0 需要 Backtest Engine：

- 驗證 `taifex-tx-monthly-contract:1.0.0` 的 ID、版本、路徑與 SHA-256。
- 以第三個星期三、休市順延下一營業日及已驗證日盤交易日計算 near leg 最後交易日。
- 在每個訊號日產生 `trading_days_to_last_trading_day`。
- 只把到期距離大於 Candidate 門檻的觀察放入參考分布。
- 持倉在距離小於等於門檻時優先退出，當期不得反手；新部位同樣禁止。
- 輸出到期安全曝險、退出次數、日曆規格雜湊與缺價零容忍證據。

## 解決結果

Backtest Engine 1.8.0 已完成：

- Product Spec 路徑、ID、版本及 SHA-256 驗證，雜湊納入 Run ID 與 Artifact Evidence。
- 依第三個星期三及已驗證日盤交易日處理名目日與休市順延。
- 每個曲線觀察保存最後交易日、調整狀態與交易日距離。
- 到期不安全觀察排除於參考分布，持倉優先退出，空手維持現金。
- 輸出到期安全退出、現金期及零不安全曝險證據。
- 以合成重現測試證明 2012-02-14 先退出後，不會在 2012-02-15 讀取已消失的 201202 持有腿。

驗證：`python -m unittest discover -s tools/backtest/tests -p "test_*.py"`，38 項全部通過。
