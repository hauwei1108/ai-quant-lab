---
gap_id: finmind-down-turnover-capitulation-research
created_at: 2026-08-21T10:06:01+08:00
reported_by: Research Agent
workflow: research-20260821-finmind-down-turnover-capitulation
step: research_only_data_and_backtest_capability
status: implemented_for_local_research
---

# FinMind 下跌成交金額集中研究能力

## 研究需要的能力

Market CLI 需逐日讀取既有 Sponsor `TaiwanStockPrice` 全市場模式，只保留四碼證券，分別加總
`spread > 0` 與 `spread < 0` 的 `Trading_money`，保存可重算的下跌成交金額占比不可變 Snapshot。
Backtest CLI 需只接受本週期凍結的 Research Hypothesis，使用 prior-only 極端占比、Bear Regime、
負 TX 訊號日與次日日盤 open-to-close 多單。

## 現有能力為何不能代替

現有四碼市場廣度只保存上漲與下跌家數；TX 成交量假說只看期貨自身總量。兩者都不能回答現貨
賣壓的資金是否集中在下跌證券，因此不得用既有欄位冒充。

## 建議的最小範圍

只新增 Market 與 Backtest 的研究公開介面、必要的確定性 loader／計算及公開契約測試。不得新增
Strategy Signal、Paper、Risk、Broker、Automation、AWS Runtime、部署或 Live 能力。
