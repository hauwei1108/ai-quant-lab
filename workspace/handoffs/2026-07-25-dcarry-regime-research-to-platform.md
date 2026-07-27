---
handoff_id: dcarry-regime-research-to-platform-20260725
created_at: 2026-07-25T08:10:29+08:00
from_agent: Backtest Agent
to_agent: Platform Tool Developer
status: resolved
---

# Directional Carry 0.2.0 研究交接

## 週期

`research-20260725-tx-dcarry-regime-v2`

## 已用 CLI

- `strategy list`
- `strategy register --file workspace/candidates/tx-directional-carry-0.2.0.yaml`
- `backtest run --strategy tx-directional-carry --version 0.2.0 --data TX --config ...`

## 結果

- Candidate 登錄成功，stage維持 `idea`。
- Backtest 在績效計算前因 `strategy_role_invalid` 停止，沒有回測結果可解讀。
- 沒有修改Candidate、參數、Regime或門檻。

## 下一步

平台任務解決 `backtest-directional-carry-regime-specialist-role-20260725` 後，必須使用同一已登錄Candidate與同一Config重跑，不得先看任何替代結果或更改設計。

## 平台完成回覆

- Engine `1.15.0` 與 50 項 Golden Tests 已完成。
- 原 `0.2.0` 因漏列既有 Engine 約束而未執行；在零績效可見的前提下建立純定義修正版 `0.2.1`，修正軌跡另有 Decision 與 Research Cycle 紀錄。
- 成功探索 Run：`bt-4aaf18016a19b26ed379`。
- 後續移交前瞻觀察；禁止把相同歷史期間當作 OOS 或 Validation。
