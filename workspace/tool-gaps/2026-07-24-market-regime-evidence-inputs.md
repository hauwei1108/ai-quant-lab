---
gap_id: market-regime-evidence-inputs-20260724
created_at: 2026-07-24T17:47:00+08:00
reported_by: Market Agent
workflow: workflows/daily/pre-market.md
step: Market Agent 判斷兩維 Regime
status: resolved
---

# Market Regime 證據輸入缺口

## 發現

Market CLI 原本只有 SMA20／60、1 日報酬與 20 日波動，無法依 `tx-daily-two-dimensional 1.0.0` 取得 SMA120、60 日報酬及不含當日的前 252 日波動分位。

## 安全處置

Cash Operations Drill 在 Market Agent 階段輸出 `uncertain` 並停止下游判斷，沒有用 SMA60 近似 SMA120，也沒有送單。

## 解決

Market CLI 已新增：

- `sma120`
- `return60`
- `volatility20_p30_252`
- `volatility20_p70_252`

兩個分位只用當日前 252 個完整 realized volatility 觀察。新增 2 項無未來資訊與「CLI 不決定 Regime」測試；Market 9/9、全平台 88/88。
