---
decision_id: taifex-closing-bid-ask-spread-research-20260829
date: 2026-08-29
status: approved_for_research_only_development
owner: Repository Owner
scope: TX daily official closing best-bid/best-ask liquidity proxy
---

# TAIFEX 收盤最佳買賣價差研究資料

使用者批准研究免費官方 TAIFEX 每日期貨行情中的最後最佳買價與最後最佳賣價，作為日頻流動性代理值。

- 僅限 TX 一般交易時段、已完成日盤與下一個完整 TX 日盤。
- 用途僅限本機歷史研究與淘汰；不得改變現有 Strategy、Paper、Risk、Broker、Automation 或 Live。
- 不購買期交所五檔歷史資料；完整五檔深度仍是另一份付費資料契約。
- 資料必須由 Market CLI 的官方 TAIFEX Adapter 取得，保存不可變快照，並保留契約、Session、最佳買／賣價與請求日期。
- 如果官方歷史欄位、日盤對應、資料量或 Backtest Coverage 不足，直接淘汰，不以替代資料、事後門檻或 Regime 擴張救援。
