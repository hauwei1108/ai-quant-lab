---
handoff_id: validation-to-portfolio-price-shock-intraday-20260727
task_id: tmf-price-shock-experimental-paper-planning-2026-07-27
cycle_date: 2026-07-27
created_at: 2026-07-27T13:39:00+08:00
from_agent: Validation Agent
to_agent: Portfolio Agent
status: experimental_paper_qualified_not_scheduled
requires_human_approval: platform_tool_gap_only
---

# TMF 價格衝擊日內反轉資格交接

## 已完成

- 探索、成本、參數穩定與完整性門檻通過。
- 20萬元一口TMF帳戶壓力測試通過。
- 確定性 Signal Runtime、Paper Broker、保護停損、收盤歸零與對帳能力已驗證。
- Strategy CLI 已切換為`experimental_paper`與`portfolio_eligible=true`。
- `live_eligible=false`，沒有真實資金或券商委託效果。

## Portfolio Agent 可做

- 在未加入活動排程前，維持策略未配置狀態。
- 等待多策略歷史重疊 CLI 完成後，評估 Carry 與反轉的同日重疊、方向衝突、相關性及合併帳戶回撤。
- Tool Gate 通過後再建立新版多策略 Paper Context，並依一口總上限決定逐日只選一個策略或持有現金。

## 目前禁止

- 不得只憑獨立績效或「機制看起來不同」宣稱組合互補已被證明。
- 不得以臨時程式或人工試算代替 CLI。
- 不得修改目前活動 Carry Selector、Context、Protocol或Automation。
- 不得建立任何新策略 Paper、Simulation 或 Live 委託。

