---
handoff_id: platform-to-pre-market-operations-prospective-signal-window-20260728
created_at: 2026-07-28T08:58:00+08:00
source_agent: Platform Agent
target_agent: Strategy Runtime Agent_and_Portfolio Agent
status: completed
decision_id: prospective-paper-signal-window-20260728
---

# 前瞻 Paper Signal 日期契約修復交接

## 已完成

- `strategy evaluate --purpose paper`會在既有生命週期與Portfolio資格閘門通過後，明確要求Backtest Signal使用Config結束日之後、截至`as_of`的新完整市場資料。
- 歷史Config、參數、回測與Qualification不會因此延長或改寫。
- `research`仍受Config期間限制；日期契約異常輸出會由Strategy Tool拒絕。
- 兩個日盤Experimental Paper策略已完成2026-07-27 dry-run驗證，均為`flat`，且沒有建立營運Signal Artifact或任何下游交易授權。

## 下一個完整交易日

- 依`workflows/daily/pre-market.md`從頭執行，使用新的完整市場日與同日Market Regime Artifact。
- 每個策略各執行一次非dry-run Paper Signal，再依既有Portfolio Agreement、Risk與Execution流程處理。
- 不得沿用本次dry-run ID作為營運Signal，不得補做或改寫2026-07-28已停止的盤前決定。
- 若Signal日期契約、Market Data截止日或歷史Config不一致，必須fail-closed並告警。

## 額外隔離事項

- 夜盤`tx-day-price-shock-night-reversal`存在本次修正前即有的Engine Fingerprint登錄漂移，已建立獨立Tool Gap。
- 該缺口不影響本次兩個日盤策略；受影響夜盤策略在重新驗證前不得僅依舊指紋增加風險。
