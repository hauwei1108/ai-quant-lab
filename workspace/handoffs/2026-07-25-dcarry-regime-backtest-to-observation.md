---
handoff_id: dcarry-regime-backtest-to-observation-20260725
created_at: 2026-07-25T08:32:00+08:00
from_agent: Backtest Agent
to_agent: Validation Agent
status: waiting_for_prospective_data
---

# Directional Carry 0.2.1 前瞻觀察交接

## 結論

`tx-directional-carry 0.2.1` 的 Engine 可執行性與 Regime 過濾已確認。歷史探索結果支持繼續觀察，但因策略設計源自已見 Regime 歸因，禁止用相同期間升級生命週期。

## 證據

- Strategy：`strategies/library/tx-directional-carry/0.2.1.yaml`
- 探索 Run：`bt-4aaf18016a19b26ed379`
- 基準 Run：`bt-54afef5baba5627a30bb`
- 前瞻協議：`workspace/observations/protocols/tx-directional-carry-0.2.1-prospective-evaluation.yaml`
- 比較基準協議：`workspace/observations/protocols/tx-directional-carry-0.1.0-prospective-evaluation-v5.yaml`

## 下一個合法動作

只可在同一批 2026-07-24 後新完整資料上並行執行 0.1.0 與 0.2.1，累積至少 252 個完整交易日及 10 次完整往返。達標後先請人類批准新的 Validation Cycle；不得自動進 Paper。
