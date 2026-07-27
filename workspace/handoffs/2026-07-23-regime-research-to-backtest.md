---
handoff_id: regime-research-to-backtest-20260723
task_id: tx-regime-aware-research-2026-07-23
cycle_date: 2026-07-23
created_at: 2026-07-23T23:33:10+08:00
from_agent: Research Agent
to_agent: Backtest Agent
status: ready
requires_human_approval: false
---

# Regime-aware 趨勢策略研究交接

## 結論與信心

Research Agent 已事前固定 `tx-trend-following` 0.2.0。假設為：20/60 趨勢訊號只在 `Bull／Bear × Normal／High` 且訊號方向一致時承擔曝險，其他狀態持有現金。

研究假設信心為中等；是否有效必須由長歷史 Backtest 與獨立 Validation 決定。

## 資料、策略與 CLI

- 資料：Market Tool 已驗證的 TX 日盤歷史 Artifact，2010-01-04 至 2026-07-23。
- Regime：`tx-daily-two-dimensional` 1.0.0。
- 策略：`tx-trend-following` 0.2.0，Strategy Library SHA-256 `6605e1b1b0969d8268f6d36368e3f173625be5d3e92d5cf1f9f657c3db4bfccd`。
- 登錄命令：`strategy register --file workspace/candidates/tx-trend-following-0.2.0.yaml`。

## 風險與假設

- Regime 邊界與驗證門檻已固定，不得依結果修改。
- 歷史 Regime 標記只可使用當日及以前資料。
- 最大成交量契約換月仍可能包含不可交易跳動。
- 回測的價格正規化報酬不是保證金帳戶報酬。

## 接收者下一步

使用 Backtest CLI 執行四個時間窗、三個參數組與三個成本情境，保存分 Regime 證據後交給 Validation Agent。不得呼叫 Risk 或 Broker。
