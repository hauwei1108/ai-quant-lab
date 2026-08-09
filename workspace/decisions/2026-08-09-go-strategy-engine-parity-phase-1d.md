---
decision_schema_version: 1
decision_id: go-strategy-engine-parity-phase-1d-20260809
created_at: 2026-08-09T12:32:26+08:00
owner: AI Hedge Fund Manager
status: approved_for_development
decision_type: platform_strategy_engine_migration
decision_source: 使用者批准 Phase 1d 並指示開始任務；既有 go-agent-runtime-architecture-20260808 已固定所有第一方可執行程式以 Go 為目標
authority_effect: none
investment_decision: false
risk_approval: false
execution_authorization: false
paper_expansion_permitted: false
live_effect: none
---

# Phase 1d：Go Strategy Engine parity

## Fact

- Go Runtime 已有 typed signal 與 research dry-run evaluate seam，但正式訊號數學仍由 Python Backtest Signal Runtime 執行。
- `tx-prior-day-carry-intraday` 的決策數學由合格歷史斜率、線性插值分位數、當日曲線資格與已對齊 Regime 組成。
- 現有 Go Market Summary 不含策略計算所需的歷史曲線，因此本 Development 不切換 Runtime caller。

## Recommendation

先建立純 Go Strategy Engine 公開 `Evaluate` seam，以 typed observations 計算 raw signal 與完整決策證據；用 Python 現行輸出固定 golden corpus。第一個垂直切片移植 `tx-prior-day-carry-intraday`，後續策略共用同一 seam。

## Human Decision

使用者已批准開始 Phase 1d，且再次確認程式部分轉為 Go。本決定不新增 Paper／Live／Risk／Broker／Automation 權限，也不代表策略有效或可上線。

## 邊界

- 允許：`internal/strategyengine/`、`tests/strategyengine/` 與本批治理／報告 artifact。
- 禁止：Runtime caller 切換、YAML parser、外部資料讀取、Strategy／Signal artifact 寫入、Python 刪除、Automation、Paper、Live、Risk、Broker。
- Verification stage：`development`；只做受影響 package 測試、格式與 tracked diff 檢查。
