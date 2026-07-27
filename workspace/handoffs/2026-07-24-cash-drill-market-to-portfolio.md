---
handoff_id: cash-drill-market-to-portfolio-20260724
task_id: simulation-cash-operations-drill-2026-07-24
cycle_date: 2026-07-24
created_at: 2026-07-24T17:49:10+08:00
from_agent: Market Agent
to_agent: Portfolio Agent
status: ready
requires_human_approval: false
---

# Cash Drill Market Regime

## 判斷

- 方向：`Bull`
- 波動：`High`
- 整體信心：0.84
- 資料截止：2026-07-23 日盤
- Regime Specification：`tx-daily-two-dimensional 1.0.0`

## 方向證據

- 收盤 44,930，高於 SMA120 39,061.83。
- 60 日報酬 +12.64%，高於 Bull 門檻 +5%。
- 兩項必要條件同時成立。

## 波動證據

- 20 日年化波動 39.19%。
- 排除當日的前 252 日 70% 分位為 28.59%，目前波動高於 High 門檻。
- 30% 分位為 15.92%。

## 反例與風險

- 收盤低於 SMA20 45,469.10，短期價格處於回落。
- 2026-07-23 日盤收盤低於開盤，盤中高低差 894 點。
- 資料距工作日 1 日，未包含 2026-07-24 尚未取得的完整日盤資料。

## 重新評估條件

取得新的完整日盤資料、方向條件不再同時成立、或波動跌回 70% 分位以下時重新判斷。

## Tool 證據

- Data status：`ef9373cf0e9243778811d77387dc99e9`
- Summary：`63675768caa9454aa37f7ff858074190`
- Regime indicators：`0133251bedcc48fa95684cd1c0297058`
