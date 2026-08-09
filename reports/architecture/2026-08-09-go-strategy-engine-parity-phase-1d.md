# Go Strategy Engine parity Phase 1d Development Receipt

- task_id：`go-strategy-engine-parity-phase-1d-first-vertical-slice`
- verification_stage：`development`
- status：`complete`
- operational_effect：`none`

## 結論

已建立純 Go `strategyengine.Engine.Evaluate` 公開 seam，並完成 `tx-prior-day-carry-intraday` 訊號數學的第一個垂直切片。Go 結果已與現行 Python `evaluate_prior_day_intraday_signal` 的六個 golden cases 逐欄比對一致。

本批只完成策略數學，不切換 Runtime caller。現有 Python evaluate 仍是營運基準；Automation、Paper、Live、Risk、Broker 與既有 Strategy／Signal artifacts 均未變更。

## Changed paths

- `internal/strategyengine/engine.go`
- `tests/strategyengine/engine_test.go`
- `tests/strategyengine/testdata/prior_day_carry_intraday_golden.json`
- `workspace/decisions/2026-08-09-go-strategy-engine-parity-phase-1d.md`
- `workspace/governance/operating-scope/ai-quant-lab-go-agent-runtime-1.4.0.yaml`
- `workspace/plans/go-strategy-engine-parity-phase-1d-1.0.0.yaml`
- `workspace/decision-impact-scans/go-strategy-engine-parity-phase-1d-initial.yaml`
- `reports/architecture/2026-08-09-go-strategy-engine-parity-phase-1d.md`

## 已固定行為

- Python 相同的線性插值 percentile。
- reference distribution 只取 as-of 前的合格觀察，並限制最近 N 筆。
- current 與 future observations 不會進入 reference distribution。
- volume ratio 上界為排他、到期安全門檻為嚴格大於。
- Regime 必須同時允許 long 與 short；uncertain 或不匹配時維持現金。
- long／short 只存在下一完整日盤，收盤後目標部位固定歸零，禁止隔夜。
- 無效設定、缺少 as-of 或 Regime 未對齊時 fail closed。

## Targeted tests

- RED：`go test -count=1 ./tests/strategyengine` 因 package 尚不存在而失敗。
- GREEN：`go test -count=1 ./tests/strategyengine` 通過。
- Oracle：直接呼叫現行 Python 函式重算同一 corpus，`python_go_golden_oracle_cases=6 status=pass`。

## Blockers

無本批 Development blocker。後續若要切換 Runtime caller，仍需先新增歷史期限結構／Regime 的 Go repository adapter，並升級至 `milestone_verification`；本批沒有推定 Market Summary 已具備這些資料。

## Next step

在同一 `Engine.Evaluate` seam 下移植三個 price-shock 引擎共用的核心數學，另開 Development 批次；全部策略完成後再集中做 Runtime Adapter 與 Milestone Verification。
