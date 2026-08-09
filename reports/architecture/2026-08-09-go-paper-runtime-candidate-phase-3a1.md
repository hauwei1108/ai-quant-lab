# Go Paper Runtime Candidate Phase 3a1

## 結論

Phase 3a1 已完成全 Go Paper Runtime Candidate 的三個 foundation seam，狀態為 `paper_runtime_candidate_slice_verified`。所有路徑維持 `operational_effect=none`、`new_risk=false`；本切片未變更既有 Windows Service Registration，服務維持 `Manual／Stopped／LocalService`，亦未變更 Automation、Paper、Risk、Broker 或 Live 狀態。

## RED → GREEN 證據

- RED：`go test ./tests/paperruntime` 在三個新 package 尚不存在時失敗；錯誤為 `no required module provides package .../internal/paperbroker`。
- GREEN：`go test ./tests/paperruntime` 通過。
- Offline regression：`go test ./tests/runtime` 通過。
- 新 package 編譯：`go test ./internal/paperruntime ./internal/paperrisk ./internal/paperbroker` 通過。
- 父任務 fan-in：`CGO_ENABLED=0 go test -count=1 ./...` 與 `CGO_ENABLED=0 go vet ./...` 通過。
- 正式 package 掃描：未發現 Python、shell、`os/exec`、網路或正式券商相依。
- Repository Audit：`report audit --cycle 2026-08-09` 通過，2,752 項檢查、0 項阻斷失敗；143 項既有歷史完整性缺口均依 lifecycle policy 分類為非阻斷。
- Windows 的 Go race detector 需要 CGO；本專案禁止 CGO，因此未以放寬架構決策的方式執行 `-race`。

## 實作結果

- `paperruntime` 以受限 `Mode` 建構子與 `Run` seam 區分 `offline_rehearsal`、`paper_candidate`；不接受任意模式字串，Candidate 固定無營運效果、不可建立新風險、不可進 Canary。
- `paperrisk` 以私有欄位 `Decision` 封裝批准／拒絕與 Evidence identity；缺 Context、Policy、Snapshot、Automation Gate、Session Evidence 或 Decision Evidence 時一律拒絕。
- `paperbroker` 為不具網路／憑證／正式券商出口的本地 ledger；提供 Submit、Settle、MonitorStop、Close、Snapshot、Reconcile，並以 CanonicalJSON SHA-256 鏈結本地事件。相同命令重播冪等，衝突命令拒絕，未知狀態必須先對帳，日終與跨午夜 05:00 後強制檢查零曝險。
- Dependency graph 測試確認三個新 Go package 不依賴 `os/exec` 或既有 Python `strategyeval`。

## 已知限制

- 這是純本地、記憶體 ledger；持久化 Paper SQLite schema、正式 Portfolio／Risk／Broker adapter、Ops／Report wiring 與日盤／夜盤／跨午夜 E2E 屬 Phase 3a2 以後工作。
- 目前不具對正式 Risk Tool 的呼叫權，也不會產生可執行的 Paper 委託；即使可封裝 approved Decision，Paper Candidate 仍固定禁止新風險。
- 依 Frozen Plan 的 stop condition，本切片未新增 SQLite migration 或外部契約；因此無需 scope change。
