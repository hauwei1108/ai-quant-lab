---
decision_id: tmf-multi-strategy-research-selection-20260727
created_at: 2026-07-27T12:06:35+08:00
owner: AI Hedge Fund Manager
status: approved
decision_type: research_candidate_selection
impact_scan_status: completed
unresolved_items: 0
---

# TMF多策略研究候選選擇

## 建議

在不影響目前TMF Carry Experimental Paper的前提下，啟動兩個互補策略的受治理研究：

1. `tmf-sideway-confirmed-reversion 0.1.0`
2. `tmf-high-volatility-breakout 0.1.0`

兩者均只使用既有Backtest Engine，先建立Schema v4 Candidate與探索證據；不得直接進入Paper。

## 證據

- 目前只有`tmf-prior-day-carry-intraday 0.1.0`具有Experimental Paper資格，無法充分驗證多策略選擇。
- Confirmed Reversion補足`Sideway × Low/Normal`；High-Volatility Breakout補足`Bull/Bear × High`。
- Strategy Library已有相同機制的TX歷史：Confirmed Reversion曾因各Walk Forward窗活動不足而`needs_revision`；High-Volatility Breakout曾因負整體報酬與低Sharpe遭拒。
- TMF資料只有2024-07-29至2026-07-24，且已被本專案查看；本輪結果只能是探索性，不能宣稱獨立OOS。

## 風險與替代方案

- 同標的微型契約不保證能改變TX機制的經濟結果；Breakout必須承受既有拒絕證據的高否證門檻。
- 兩個既有Engine都是跨日狀態策略，尚不符合目前`end_of_day_flat`的Paper Context。
- Strategy Runtime目前未支援這兩個Engine的Paper Signal；即使探索回測良好，仍有明確Tool Gap。
- 替代方案是只研究與目前Carry相近的策略，但無法有效補足Regime覆蓋。

## 批准後影響

- 建立研究週期、兩個Candidate、固定Config與探索評估Plan。
- 使用Strategy CLI登錄Idea，使用Backtest CLI建立探索性證據。
- 不修改目前Paper Context、Protocol、Automation、Risk、資金或Live權限。

## 研究結果

- `tmf-high-volatility-breakout 0.1.0`：探索性否證。總報酬約-5.87%、Sharpe -0.297、6筆完整往返全部為多單，失敗突破率83.33%；保持`backtested`且不得進入Paper。
- `tmf-sideway-confirmed-reversion 0.1.0`：資料覆蓋不足。375筆評估觀察沒有`Sideway × Low/Normal`，因此沒有armed、進場或交易；保持`backtested`且不得進入Paper。
- 依事前順序在Baseline失敗後短路，沒有執行成本與參數變體，也沒有呼叫正式`backtest validate`。
- 本輪沒有Candidate取得`validated_candidate`；目前TMF Carry Experimental Paper完全不變。

## 決策影響掃描

- 掃描紀錄：`workspace/decision-impact-scans/tmf-multi-strategy-research-selection-20260727.yaml`
- 需要同步：研究週期、Candidate、Config、Backtest、Handoff、Observation／Tool Gap及Audit。
- 不需修改：目前Paper策略與營運排程。
- 第二次掃描結果：2026-07-27T12:13:56+08:00完成；沒有新發現的影響面。
- 驗證：189項Tool測試通過；Memory Audit 6/6；Report Audit 1,074項檢查、0項阻斷失敗。
- 未處理項目：0。

## 人類決定

2026-07-27使用者指示「開始準備新策略」，批准在Research Context內啟動上述兩個候選；未批准Paper、Live、資金或風險變更。
