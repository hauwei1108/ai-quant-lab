---
gap_id: finmind-top10-turnover-concentration-research
created_at: 2026-08-21T10:46:41+08:00
reported_by: Research Agent
workflow: research-20260821-finmind-top10-turnover-concentration
step: research_only_data_and_backtest_capability
status: implemented_for_local_research
---

# FinMind 前十大成交金額集中度研究能力

## 研究需要的能力

Market CLI 需逐日讀取既有 Sponsor `TaiwanStockPrice` 全市場模式，只保留四碼證券，保存總成交金額、
前十大成交金額、前十大占比、HHI、有效證券數與可重算的不可變 Snapshot。Backtest CLI 只接受本週期
凍結的 Research Hypothesis，使用 prior-only 極端占比、已完成 Regime 與 TX 同向確認，固定下一日盤
Bull-long／Bear-short。

## 現有能力為何不能代替

現有下跌成交占比只分配上漲與下跌證券的成交金額，沒有保存個別證券排名，無法重算前十大占比；
四碼廣度則只保存家數。既有不可變 Snapshot 不得原地增加欄位或改寫。

## 批准的最小範圍

只新增 Market 與 Backtest 的研究公開介面、必要的確定性 loader／計算及公開契約測試。不得新增
Strategy Signal、Paper、Risk、Broker、Automation、AWS Runtime、部署或 Live 能力。
