---
handoff_id: research-to-backtest-tmf-cross-session-reversal-20260727
task_id: research-tmf-cross-session-reversal-2026-07-27
cycle_date: 2026-07-27
created_at: 2026-07-27T23:25:30+08:00
from_agent: Research Agent
to_agent: Backtest Agent
status: blocked_by_tool_gap
requires_human_approval: false
---

# TMF價格衝擊跨Session反轉研究交接

## 使用的資料與 Tool

- Memory CLI：Index `memory-index-6e82b81e43725da8fd53`，Audit 6／6通過；兩次研究Recall均為0筆。
- Market CLI：TMF資料涵蓋2024-07-29至2026-07-27；最新完整日盤為2026-07-27，最新完整夜盤為2026-07-24，當前未完整夜盤已由Tool排除。
- Strategy CLI：Library共19個版本；沒有跨越05:00持有至下一日盤的登錄Engine。
- Backtest CLI：`tx-day-price-shock-night-reversal` Fingerprint為`58be76e22dde77e9e4cfd82b20180fc38fd898532c1d47e6bd59974ee80bb204`，固定05:00歸零並禁止post-session exposure。

## 結論與證據

Research Agent保留一個`regime_specialist` Idea：只在Bull × Normal／High、同一明確TMF near契約、週末與長假不進場的條件下，測試日盤價格衝擊反轉從夜盤15:00延伸至下一完整日盤13:45是否比05:00歸零基準有正增量優勢。

Idea具有可否證性，但沒有可用的登錄Engine，因此本輪正式Candidate為0、Backtest為0。不得用現有Engine取消05:00歸零或人工拼接報酬。

## 風險與假設

- 05:00至08:45停損不可執行，必須採下一可交易價的保守跳空成交。
- 既有相同商品與價格衝擊家族歷史已被研究團隊看過，未來歷史結果只能標記`prospective_required`。
- 本研究不授權週末持倉；這是第一版風險簡化，不限制日後另行研究週末策略。
- 現行`tmf-day-price-shock-night-reversal 0.1.0`仍須05:00歸零。

## 未完成事項

- Tool Gap：`workspace/tool-gaps/2026-07-27-tmf-day-price-shock-cross-session-reversal-engine.md`
- 尚未建立Candidate、Config、Backtest、Validation、Risk Stress、Qualification或Paper排程。

## 接收者下一步

在獨立跨Session Engine正式登錄並有Golden Tests前，Backtest Agent停止。本交接不授權平台開發；若未來Tool Gap由平台任務解決，Research Agent須以新週期重新核對Library與資料重用，再決定是否建立正式Candidate。
