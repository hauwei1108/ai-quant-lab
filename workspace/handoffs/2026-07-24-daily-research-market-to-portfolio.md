---
handoff_id: daily-research-market-to-portfolio-20260724
task_id: daily-research-investment-team
cycle_date: 2026-07-24
created_at: 2026-07-24T20:12:45+08:00
from_agent: Market Agent
to_agent: Portfolio Agent
status: ready
requires_human_approval: false
---

# 每日研究 Market Regime 交接

## 結論

- TX 日盤 Regime：`Bull × High`
- 整體信心：0.90
- 資料截止：2026-07-24 日盤
- Regime Artifact：`regime-tx-20260724-bull-high`

## 證據

- 收盤 43,905，高於 SMA120 39,163.775。
- 60 日報酬 10.46%，高於 Bull 門檻 5%。
- 20 日年化波動 39.87%，高於排除當日的 trailing 70% 分位 29.03%。
- Summary Run：`25b4e5ca29684650a4b4d4f8b0fa5437`
- Indicators Run：`ca8da16d505149dc8c5b8b8793f75ea2`

## 風險與重新評估

- 高波動下分類可能快速改變；下一個完整日盤必須重新評估。
- 僅適用日頻日盤，不推論夜盤或盤中狀態。
- 任一來源雜湊不一致時停止下游。
