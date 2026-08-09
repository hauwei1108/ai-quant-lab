# Go Strategy／Market Adapters Phase 1b 實作報告

## 結論

Phase 1b 已完成，驗證等級為 `offline_verified`。Go 現在可透過固定、唯讀的相容層讀取正式
Strategy 與 Market JSON CLI 契約，並由 `contractprobe` 直接驗證 Repository 真實資料。

本階段是已批准的 `expand-migrate-contract` 過渡：新增程式均為 Go，但 production adapter
暫時以無 shell、固定腳本、固定 UTF-8 與 Python `-B` 呼叫既有 Python CLI。這不是最終全 Go
遷移完成，也未把 Adapter 接入交易 Runtime、Automation、Paper 或 Live。

## Fact

- `internal/toolclient` 只允許固定 Strategy／Market 命令矩陣，不接受任意命令、shell、輸出檔案或
  缺少 `session` 的 Market summary；限制 stdout／stderr 大小並拒絕無效 UTF-8。
- production process 固定 `PYTHONUTF8=1`、`PYTHONIOENCODING=utf-8` 與 Python `-B`，執行後不會
  在 Repository 產生 `__pycache__` 或 `.pyc`。
- `internal/strategycatalog` 提供 `List`／`Get`，分離 Candidate stage 與 Lifecycle stage，驗證
  Evidence SHA-256，並對 Schema v3 以上的 `strategy_role` 執行必填與允許值 fail-closed。
- `internal/marketdata` 提供 `Status`／`Summary`。day 必須是 `position` 且同日完成；night 必須是
  `after_market` 且跨午夜完成；all 必須同時含兩者且跨午夜完成，非預期 session key 一律拒絕。
- `cmd/contractprobe` 提供 `strategy list/show` 與 `market status/summary`。成功結果的 domain
  Evidence 位於正式 envelope 頂層；entropy 失敗時的 fallback run ID 仍為不同的 32 位 lowercase hex。
- `go.mod`、`go.sum`、既有 Python／CMD、Strategy Library、Context、Automation、Paper、Live、Risk、
  Broker 與歷史 Evidence 均未變更。

## 真實資料驗證

- `strategy list`：成功，讀取 21 個策略。
- `strategy show --id tmf-prior-day-carry-intraday --version 0.1.0`：成功，Candidate `idea`、
  Lifecycle `experimental_paper`，頂層 Evidence 1 筆。
- `market status --product TMF`：成功，頂層 Evidence 6 筆。
- `market summary --product TMF --session day`：2026-07-30，`position`，13:45 同日完成。
- `market summary --product TMF --session night`：2026-07-30，`after_market`，次日 05:00 完成。
- `market summary --product TMF --session all`：同時含 `position` 與 `after_market`，次日 05:00 完成。

## Parent Fan-in

- Toolclient、Strategy Catalog、Market Data 與 Contractprobe 均由子 Agent 執行並回報。
- 父 Thread 對最新四份 immutable Handoff 與 External Parent Report 執行 exact binding、OS resolver、
  Handoff SHA-256、changed-file SHA-256 與依賴鏈驗證，全部通過。
- 修正歷史以 `supersedes` 新增 Handoff，沒有改寫已封存交接證據。

## Independent Review

初次審查指出 UTF-8 parity、run ID、session 完整性、summary 參數、頂層 Evidence 與
Schema v3+ `strategy_role` fail-closed 等缺口。全部修正並重跑 closure review：

- Standards：P0 = 0、P1 = 0。
- Spec：P0 = 0、P1 = 0、scope creep = 無。

## 驗證

- Go 1.26.5 Windows/amd64。
- `go test -count=1 ./...`：通過。
- `go vet ./...`：通過。
- `python -m unittest tools.common.tests.test_cli_contract_baseline`：2 tests 通過。
- Strategy、Market day／night／all 六個真實 contractprobe：全部成功。
- `git diff --cached --check`：通過。
- `report audit --cycle 2026-08-09`：2,752 checks、0 blocking failures、143 legacy gaps。
- Audit Artifact：`reports/audit/2026-08-09/audit-07dbe8ed94cc.json`，SHA-256
  `d3884325510cc229598d624c6ff020532164f313ba4c5be714dc05c334f8d253`。

## 已知邊界

- 目前 Adapter 仍啟動既有 Python Strategy／Market CLI；它是遷移相容層，不代表 Python 已移除。
- `strategy evaluate`、訊號產生、Go Runtime wiring、即時行情、SQLite／Outbox、Shioaji、Windows
  Service 與 Caller 切換仍不在本階段。
- 既有 `workspace/tool-gaps/resolutions/2026-08-03-rc24-audit-lifecycle-policy.yaml` 格式錯誤仍會使
  `report tool-gaps --status unresolved` 回傳 `artifact_invalid`。它不阻擋本次 offline/read-only
  Phase 1b，但阻擋任何 Operational Release，須另案修正。

## Recommendation

下一階段應規劃 Phase 1c：把 `strategy evaluate`／訊號契約移植至 Go，將本次唯讀 Adapter 接入
deterministic Runtime 的 market／signal ports，仍維持 offline rehearsal；完成新的 Frozen Plan、
測試、Preflight 與獨立 QA 前，不得啟用 Automation、Paper 或 Live。

## Human Decision

本批沒有新增架構決定。全數實作位於已批准的 Go-only target、Scope 1.2.0 與 Frozen Phase 1b
Plan 內；移除 Python 相容層、選擇 storage driver、Caller 切換及任何營運啟用仍需後續明確批准。
