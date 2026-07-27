---
handoff_id: validation-rejects-high-volatility-breakout-20260724
task_id: backtest-validate-high-volatility-breakout-2026-07-24
cycle_date: 2026-07-24
created_at: 2026-07-24T17:39:20+08:00
from_agent: Validation Agent
to_agent: Review Agent
status: rejected
requires_human_approval: false
---

# Validation 拒絕 High-Volatility Breakout

## 正式決定

Validation `val-bcc099bb48cdc708dc3a` 為 `rejected`。策略保持 `backtested`，Portfolio、Paper 與 Live 均不可使用。

## 硬性拒絕原因

- 基準總報酬 -0.74%，未建立正向整體樣本外優勢。
- Sharpe 0.04，低於事前門檻 0.30。

## 其他脆弱性

- 參數鄰域只有 3/9 為正，低於 66%。
- 4 點單邊成本後總報酬 -2.04%。
- 多單 -1,205 點，空單 +145 點，方向績效不平衡。
- 失敗突破率 58.5%，58.5% 的退出由 Regime 邊界觸發。

## 通過項目

- 禁止與 uncertain Regime 曝險皆為 0。
- 最大回撤 -22.53%，在 -35% 限制內。
- 兩個正報酬 Walk Forward／四個，達 50%。
- 合計 41 筆往返，多 19、空 22，活動證據足夠。

## Review 邊界

不得以調整 `max_holding_days` 或 `atr_stop_multiple` 的較佳單一結果建立 0.1.1。若研究新機制，必須提出不同且可否證的經濟假設、新版本及新的前瞻資料政策。
