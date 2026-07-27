---
tool_gap_id: market-contract-expiry-calendar-20260724
created_at: 2026-07-24T18:25:00+08:00
reported_by: Research Agent
task_id: research-tx-term-structure-carry-2026-07-24
status: resolved
severity: blocking
resolved_at: 2026-07-24T18:28:00+08:00
---

# Market CLI 缺少 TX 契約到期／最後交易日證據

## 原因

0.1.0 僅靠近次月成交量比決定換月，仍持有 201202 near leg 進入 2012-02-15 到期日，導致結算價缺失並被完整性硬性拒絕。

0.2.0 若要事前退出，Research Agent 必須透過正式 CLI 取得：

- TX 月份契約最後交易日規則及版本化來源。
- 指定月份的預定最後交易日。
- 遇休市日的調整規則與本地交易日證據。
- 每個訊號日距離最後交易日的交易日數。

## 邊界

不得以回測資料最後出現日、未來價格、臨時腳本或 Agent 記憶替代。Market Tool 只提供日曆事實，不得決定策略退出門檻。

## 解決結果

- 新增版本化規格 `rules/product-specs/tx-1.0.0.json`，來源為 TAIFEX 臺股期貨契約規格。
- 新增 `market contract-calendar --product TX --contract <YYYYMM> [--as-of <date>]`。
- 歷史日期以已驗證 TX 日盤交易日確認第三個星期三或順延的下一營業日。
- 未來超出本地日曆時只回傳名目日期與警告，不宣稱調整已驗證。
- 201202 契約驗證：最後交易日 2012-02-15；2012-02-14 距離一個交易日。
- Market 測試 14/14 通過；CLI 未輸出退出或交易決策。
