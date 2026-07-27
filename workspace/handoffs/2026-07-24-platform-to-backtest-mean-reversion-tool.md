---
handoff_id: platform-to-backtest-mean-reversion-tool-20260724
created_at: 2026-07-24T00:04:40+08:00
from: Platform Tool Developer
to: Backtest Agent
status: ready
---

# Sideway Mean Reversion Backtest Tool 交接

## 結論

Backtest Engine 1.4.0 已具備 `tx-sideway-mean-reversion` 0.2.0 所需能力。Tool Gap 已解除，但策略仍維持 `idea`，尚未產生任何正式績效或 Validation 結論。

## 固定輸入

- Candidate：`workspace/candidates/tx-sideway-mean-reversion-0.2.0.yaml`
- Strategy Library SHA-256：`403b29598e30374d73c2208f60cef7b7bcfad15682629c22ff73357f9bf861f0`
- Validation Plan：`workspace/validation/plans/tx-sideway-mean-reversion-0.2.0.yaml`
- Config：`workspace/validation/configs-sideway/`
- Validation Policy：`strategy-validation-policy` 2.0.0

## Tool 證據

- `backtest health` 回報 Engine 1.4.0 與兩個支援策略。
- Mean Reversion 引擎保存逐筆交易與完整往返交易。
- 必要統計包含多空往返數、勝率、平均持有期、停損退出與 Regime 退出比率。
- Config 超出 Candidate 凍結參數空間時會拒絕執行。
- 自動測試覆蓋狀態轉移、退出原因、禁止同期間反手與無未來資訊。

## Backtest Agent 下一步

依 `skills/backtest-strategy/SKILL.md` 使用 Plan 中的 `evidence_configs` 執行正式回測。不得修改門檻、規則、參數空間或只保留較佳方向；完成後才交給 Validation Agent。
