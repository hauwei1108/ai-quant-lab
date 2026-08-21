---
gap_id: bull-pullback-recovery-backtest-engine
created_at: 2026-08-20T23:27:26+08:00
reported_by: Research Agent
workflow: research-20260820-bull-confirmed-pullback-recovery
step: registered_engine_capability_precheck
status: resolved_for_research_hypothesis_only
---

# Bull 回檔確認修復的精確 Research Backtest Engine

## 解決狀態

已新增 `tx-bull-pullback-recovery` 的最小確定性 Engine，但只接受凍結 Research Hypothesis。
它沒有 Strategy Library、Signal、Paper、Risk、Broker、Automation、AWS Runtime 或 Live 能力。
原凍結假說已完成 TX Discovery，因只有 18 筆完整往返、低於事前 30 筆門檻而淘汰；不需要再補正式
Candidate 或交易 Runtime 能力。

## 研究需要的能力

只在已完成的 Bull Regime 且 SMA20 高於 SMA120 時，先以「收盤低於 SMA20 一個 ATR14」進入
等待狀態；至少隔一個完整交易日確認價格回升後才建立多單，並以回到 SMA20、固定 ATR 停損、
Regime／趨勢失效、換約、到期安全或最長持有日數退出。整個策略最多一口，退出當期不可重進。

## 現有能力為何不能代替

- `tx-trend-following` 只有均線方向與持有／退出狀態，沒有回檔 armed state 或回升確認。
- `tx-sideway-confirmed-reversion` 的正式契約固定為 `Sideway × Low/Normal` 雙向反轉，不能拿來測
  Bull-only 的順勢回檔修復。

使用任何近似引擎都會改變實際 Signal、Holding 或 Regime Exposure，因此不得建立 Candidate、
Coverage 或績效結果冒充原假設。

## 已採用的最小解法

依使用者批准，只新增一個研究專用、無 Signal／Paper／Risk／Broker／Live 能力的確定性 Engine，
精確實作已凍結 idea 的狀態轉移、成本、明確契約與完整性輸出。研究結果不建立 Candidate，亦不影響
2026-08-21 的單日 Experimental Paper。
