---
handoff_id: investment-team-to-platform-high-volatility-backtest-20260724
task_id: strategy-paper-readiness-audit-2026-07-24
cycle_date: 2026-07-24
created_at: 2026-07-24T17:31:00+08:00
from_agent: AI Investment Team
to_agent: Platform Agent
status: ready
requires_human_approval: false
---

# High-Volatility Breakout Backtest Tool 交接

## 原因

Strategy Library 沒有可進 Paper 的策略。`tx-high-volatility-breakout 0.1.0` 是已登錄且規格完整的 Idea，可繼續研究，但目前被 Backtest CLI Gap 阻斷。

## 固定輸入

- Candidate：`strategies/library/tx-high-volatility-breakout/0.1.0.yaml`
- Candidate SHA-256：`cb9ec16aec2396334869a6e31a6bef8990d0154c1ecca3ab0c9f33ec8627ca66`
- Tool Gap：`workspace/tool-gaps/2026-07-24-backtest-high-volatility-breakout.md`
- Regime Spec：`rules/market-regime/tx-daily-1.0.0.yaml`
- 資料：FinMind TX 日資料至 2026-07-23

## 平台邊界

只補齊通用 Backtest CLI 能力與測試，不調整 Candidate 參數、不修改 Validation 門檻、不宣告績效、不升級策略。完成後必須交還 Backtest Agent 透過 CLI 執行。
