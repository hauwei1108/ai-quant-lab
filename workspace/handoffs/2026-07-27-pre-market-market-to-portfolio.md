---
handoff_id: pre-market-market-to-portfolio-20260727
task_id: experimental-paper-tmf-intraday
cycle_date: 2026-07-27
created_at: 2026-07-27T08:24:42+08:00
from_agent: Market Agent
to_agent: Portfolio Agent
status: completed
requires_human_approval: false
---

# TMF Regime與Signal盤前交接

## 使用的資料與 Tool

- Market Summary：`workspace/runs/evidence/2026-07-27-tmf-experimental-paper-pre-market-summary.json`
- Market Indicators：`workspace/runs/evidence/2026-07-27-tmf-experimental-paper-pre-market-indicators.json`
- Market Regime：`workspace/market-regimes/2026-07-24/regime-tmf-20260724-bull-high.json`，SHA-256 `16c7825ec147b092673eb629c4da6f7910c6fdeb83b59b6651149e0440ed86c0`
- Strategy Signal：`workspace/signals/2026-07-24/sig-bf7835c62108ad4ecb70.json`，SHA-256 `8f98b679b3990805149685d74697f67050faf5727fa39e93b70de4fca25d8ef5`

## 結論與證據

- 最新完整日為2026-07-24，未對週末或2026-07-27未完成日盤製造資料。
- Regime為`Bull × High`、信心0.95。
- 策略生命週期為`experimental_paper`且`portfolio_eligible=true`，但`raw_signal=flat`、`effective_signal=flat`。

## 風險與假設

- 日頻Regime不代表盤中即時狀態；臨時休市與盤中資料仍須持續監控。
- flat Signal不得被Portfolio改為方向性委託。

## 未完成事項

- 由Portfolio Agent依Paper Snapshot正式決定現金或委託。

## 接收者下一步

- 維持現金，除非存在同日、同商品、同Regime且非flat的合格Signal。
