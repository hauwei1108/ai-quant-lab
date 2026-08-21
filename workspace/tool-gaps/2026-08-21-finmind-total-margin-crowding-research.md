---
gap_id: finmind-total-margin-crowding-research
created_at: 2026-08-21T09:12:33+08:00
reported_by: Research Agent
workflow: research-20260821-finmind-total-margin-crowding
step: research_only_data_and_backtest_capability
status: resolved_for_research_hypothesis_only
---

# FinMind 全市場融資擁擠研究能力

## 研究需要的能力

Market CLI 需唯讀同步 `TaiwanStockTotalMarginPurchaseShortSale` 中唯一的
`MarginPurchaseMoney` 日資料，驗證餘額會計恆等式並保存不可變 Snapshot。Backtest CLI 需只接受
本週期凍結的 Research Hypothesis，使用 prior-only 融資增幅門檻、Bear Regime、負 TX 訊號日與
次日日盤 open-to-close 空單。

## 現有能力為何不能代替

目前 Market CLI 沒有全市場融資資料契約；現有法人廣度、法人收盤價換算、期貨部位及市場廣度皆是
不同經濟機制。現有 Backtest Engine 也沒有融資餘額增幅輸入，不能用相近訊號冒充。

## 批准的最小範圍

使用者批准只新增 Market 與 Backtest 的研究公開介面、必要的確定性 loader／計算及公開契約測試。
不得新增 Strategy Signal、Paper、Risk、Broker、Automation、AWS Runtime、部署或 Live 能力。

## 已核准的歷史尾差處理

正式績效回測前先發現 2005-05-16 的 provider 歷史欄位相差新台幣 1,000 元；完整診斷再確認
2005-2018 只有 2018-10-05 一天達 2,000 元，其餘日期均未超過 1,000 元。使用者選擇 A：Market
CLI 保存可重算的差額，只接受絕對值不超過 2,000 元；Backtest CLI 再次驗證相同上限。任何較大
差額仍拒絕，且不因此改變訊號、門檻、方向、Regime、成本或樣本切分。

## Resolution

Market CLI 與 Backtest CLI 的研究能力、公開契約測試及 2,000 元硬上限已完成。Strategy CLI 未新增
此研究專用 Engine；凍結 Discovery 已直接淘汰假說，因此不建立 Strategy Library、Signal、Paper
或任何交易 Runtime 能力。
