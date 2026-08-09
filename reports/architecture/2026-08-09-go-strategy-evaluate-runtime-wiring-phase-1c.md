# Go Strategy Evaluate／Runtime Wiring Phase 1c 實作報告

## 結論

Phase 1c 已完成，驗證等級為 `offline_verified`。Go Runtime 現在可以透過正式的唯讀
Market／Strategy adapters 取得市場摘要、執行固定的策略評估、產生 typed signal，並完成
deterministic offline rehearsal。

這不是 Paper／Live Caller 切換。Portfolio、Risk、Execution 與 Reconciliation 仍由既有 sealed
Replay adapter 提供；`runtime_mode=offline_rehearsal`、`operational_effect=none`，且所有 Risk、Broker、
New Risk 與 Canary 權限旗標均為 `false`。

## Fact

- `internal/toolclient` 新增固定 `strategy evaluate` 呼叫，只允許 `purpose=research` 與 `--dry-run`，
  使用 Python `-B`、固定 UTF-8、固定腳本及無 shell argv；拒絕任意命令、額外引數及離開 Repository
  的 strategy/config 路徑。
- `internal/strategyeval` 嚴格驗證 evaluate 的 identity、as-of、signal window、raw/effective signal、
  authority、artifact-null 與 Evidence；正式 `market_manifest` Evidence 的 extension metadata 已相容，
  但不擴張 Runtime 的最小 Evidence interface。
- `internal/runtime` 只開放 MarketSnapshotPort 與 SignalCalculationPort；PortfolioTargetPort、
  RiskDecisionPort、ExecutionPort、PositionReconciliationPort 仍要求 package-private sealed port。
- `internal/runtimeintegration` 將 Market summary 與 evaluate 結果轉成 deterministic MarketFrame／
  StrategySignal；`long/short/flat` 映為 `1/-1/0`，所有 identity、session、as-of、window、authority 與
  SHA-256 mismatch 均 fail closed。
- `quant-runtime` 保留既有 `run`，新增 strict `run-integrated --input --output`。新命令只接受 TMF，
  拒絕 unknown／missing／type mismatch／trailing JSON、無效必填文字、TX 與非 TempDir output。
- `go.mod`、`go.sum`、既有 Python／CMD、Strategy Library、Context、Automation、Paper、Live、Risk、
  Broker、workspace/data、workspace/signals 與歷史 Evidence 均未修改。

## 真實資料與 Session 驗證

- Day：TMF 2026-07-30 完整日盤 summary，加上
  `tmf-prior-day-price-shock-intraday-reversal:0.1.0` research dry-run evaluate，`run-integrated` 成功。
- Night：TMF 2026-07-30 完整夜盤 summary，加上
  `tmf-day-price-shock-night-reversal:0.1.0` research dry-run evaluate，`run-integrated` 成功。
- Cross-midnight：以 `cross_midnight` Policy Lease 與 `SessionAll` mapping 完成 offline no-trade contract
  scenario；它不是營運跨午夜 E2E。
- 真實 day/night probe 前後的 `workspace/signals` tree hash 相同，沒有產生或改寫 Signal Artifact。

## Parent Fan-in

- Foundation、Strategy Evaluate、Runtime Integration 與 CLI 均由 Terra／Luna 子 Thread 依 Frozen Plan
  執行；父 Thread 驗證實際檔案 SHA-256、immutable Handoff、supersedes chain、write set 與 exact
  External Parent Report OSResolver binding。
- 初版 Strategy Evaluate Handoff 因正式 Evidence extension 相容性問題被拒絕，之後以 correction
  Handoff supersede；初版 CLI Handoff因 strict semantic validation 與 TMF Scope 缺口，以另一份
  correction Handoff supersede。舊 Handoff 均保留未改寫。
- 最終 canonical write set 無衝突；所有 accepted Parent Report 均通過 strict validator。

## Independent Review

初次雙軸 review 找到 strict manifest semantic validation、TMF Scope、尚待完成的 Report／Rescan 與
版本控制收尾。程式缺口已修正並重新測試；版本控制已同步後執行 closure review：

- Standards closure：P0 = 0、P1 = 0、P2 = 0。
- Spec closure：P0 = 0、P1 = 0、P2 = 0、scope creep = 無。

## 驗證

- Go 1.26.5 Windows/amd64。
- `go test -count=1 ./...`：通過。
- `go vet ./...`：通過。
- `python -m unittest tools.common.tests.test_cli_contract_baseline`：2 tests 通過。
- `git diff --check`、gofmt、YAML parse、SHA-256 與 staged secret scan：通過。
- `report audit --cycle 2026-08-09`：2,752 checks、0 blocking failures、143 legacy gaps。
- Audit Artifact：`reports/audit/2026-08-09/audit-07dbe8ed94cc.json`，SHA-256
  `d3884325510cc229598d624c6ff020532164f313ba4c5be714dc05c334f8d253`。

## 已知邊界

- 本階段完成的是 Go evaluate contract adapter、typed signal path 與 Runtime wiring；正式 evaluate
  仍由固定的既有 Python Strategy CLI／Backtest Signal Runtime 計算。原始策略數學尚未重寫成 Go，
  因此不得宣稱已完全移除 Python。
- `run-integrated` 只供 offline rehearsal；未建立營運 Caller、Scheduler、Windows Service、SQLite、
  即時行情、Shioaji、Risk Tool 或 Broker Tool adapter。
- 既有 `workspace/tool-gaps/resolutions/2026-08-03-rc24-audit-lifecycle-policy.yaml` 格式錯誤仍會使
  Tool Gap inventory 回傳 `artifact_invalid`。它不阻擋本次 offline Phase 1c，但繼續阻擋任何
  Operational Release。

## Recommendation

下一階段若要繼續去除 Python，應另行凍結「原始策略／Backtest signal math 的 Go 重寫」Plan，建立
Python／Go golden parity corpus 後再遷移；不得直接把本 compatibility adapter 視為 migration complete。

## Human Decision

本批沒有新增人類架構決定。Go-only target、expand-migrate-contract、只開放唯讀 Runtime seams、
offline-only 與 TMF 範圍均來自既有批准。原始策略數學重寫、營運 Caller 切換、Automation、Paper、
Live、Risk、Broker 或任何新依賴仍需獨立決策與 Release Gate。
