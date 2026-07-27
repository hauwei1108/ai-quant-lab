---
handoff_id: platform-to-portfolio-multi-strategy-compare-20260727
task_id: portfolio-compare-development-approved-20260727
created_at: 2026-07-27T13:54:00+08:00
from_agent: Platform Agent
to_agent: Portfolio Agent_and_Validation Agent
status: capability_ready
requires_human_approval: false
---

# 多策略歷史比較能力交接

## 能力

Backtest 1.18.0 已提供不可變`portfolio-compare`，只計算事前固定的日期對齊、重疊、衝突、相關性及帳戶情境，不替 Agent 做最終配置。

## 實際結果

- 共同觀察：357日。
- 任一策略活動：73日。
- 重疊：17日，佔23.29%。
- 同向重疊：6日；反向重疊：11日。
- Candidate獨有活動：13日。
- 活動聯集P&L相關性：0.1996。
- 主要`agreement_then_cash`情境：合併P&L 48,520元、Sharpe 1.0049、最大回撤22,860元。
- 同期間Carry：P&L 41,460元、Sharpe 0.8952、最大回撤27,360元。
- 12項事前Gate全部通過。

## Portfolio邊界

- 比較結果只准許Portfolio Agent進行活動多策略Context決策，不是Tool自行選擇。
- 建議的主要規則為：只有一個非flat訊號時選該策略；兩者同向時選Carry一口；兩者反向時全現金。
- 不得同時持有兩口，不得用當日事後損益選策略，不得改成Live。

