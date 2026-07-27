---
tool_gap_id: tmf-overnight-gap-daily-loss-20260725
created_at: 2026-07-25T02:24:32+08:00
reported_by: Risk Agent
status: closed_as_strategy_limitation
severity: blocking_for_current_strategy_paper
---

# 微型台指隔夜跳空與單日損失界線衝突

## 已具備能力

- TX 訊號映射至 TMF 執行的版本化 Execution Profile。
- 20 萬元帳戶、每口 10 元點值、31,800 元保證金與保守交易成本模型。
- 進場前 4,000 元預定最大損失與保護停損。
- 保守跳空成交、帳戶高水位回撤、單日已實現與未實現損益壓力測試。
- Paper Broker 保護停損監控與不可覆寫事件鏈。

## 實證缺口

`stress-13f6bce846db5f189015` 顯示：

- 最大峰谷回撤 37,700 元，未超過 40,000 元硬界線。
- 保證金 31,800 元，未超過 80,000 元界線。
- 進場前預定損失 4,000 元，符合界線。
- 最差單日損益 -14,780 元，超過 -10,000 元硬界線。
- 21 筆停損中有 9 筆因跳空超過進場前預定損失。

TMF 已是目前 Tool 支援的最小適當台灣指數期貨，且授權最多與最少可交易量都是一口，無法再用減少口數解決。

## 影響

目前 TX Directional Carry 映射 TMF 不具 Paper Trading 資格。Risk Tool 的拒絕不可覆寫，歷史總報酬也不能抵銷單日風險違規。

## 非程式修正

這不是缺少停損程式；隔夜跳空可能直接越過停損價。可行方向是：

1. 保持風險界線，現有策略只做 Shadow Observation，另行研究日內平倉策略。
2. 由人類修改每日損失界線後，重新建立 Mandate、Execution Profile、壓力測試及完整驗證。
3. 由人類擴大商品範圍至具有結構性有限損失的商品，再建立全套 Product Spec、Market、Backtest、Risk 與 Broker 能力。

任何方向都不得直接升級目前策略或啟用 Paper／Live。

## 2026-07-25 結案方式

本項不是待修程式，而是既有隔夜策略的實證風險限制，因此以「策略不合格」結案：

- `tx-directional-carry 0.1.0`映射TMF的隔夜Paper路徑持續禁止，不調寬Risk Tool。
- 已另立`tmf-prior-day-carry-intraday 0.1.0`，每個日盤收盤後部位固定為零，作為不繞過風險界線的替代研究路徑。
- 替代策略只有探索結果，仍須完成252個新完整交易日與20筆新往返；不得用它反向宣稱原隔夜策略已修復。
