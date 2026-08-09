# Go Operational Runtime Phase 3b 里程碑報告

## 結論

Phase 3b 已完成為 `windows_service_candidate_configuration_verified_stopped`。Repository 現在具備全 Go 的年度 TAIFEX Schedule Plan、Windows SCM Service mode、唯讀 Registration 核對，以及自包含、可回滾的部署 bundle 控制。

這不是 Paper Runtime 上線：`AIQuantLabRuntime` 仍為 `Manual / Stopped / LocalService`，ProgramData binary 與 config 仍不存在，沒有執行部署 apply、Service start、Automation 變更、Paper 新風險或 Live。

## 已完成

- 嚴格載入版本化 TAIFEX 2026 日曆；週末、排定休市、突發休市與未知年度 fail closed。
- Contract 2.13.3、Calendar 與 Registry 同時做 SHA-256 binding；Registry 的日夜 monitor window 另做語意核對。
- 展開有限年度日／夜／跨午夜 Schedule Plan；跨午夜保留前一交易日身分。
- Exposure monitor 使用一筆 window Claim、5 分鐘程序內 cadence 與唯一 occurrence identity，避免撞上既有 SQLite 唯一鍵。
- Missing Start retry 使用 attempt 1；attempt 1 expired 才使用 attempt 2；active／terminal 會短路。
- Windows native SCM adapter 支援 STOP、SHUTDOWN、INTERROGATE，並以可替換 interface 供測試 fake 使用。
- `quant-runtime-service --service --config` 已存在，但 Phase 3c Gate 在呼叫 SCM dispatcher 前固定拒絕。
- `quant-runtime-deploy` 只提供候選 staging 與 Registration read-only verify，沒有 install、start、automatic 或 ProgramData apply 入口。
- 部署 bundle 固定包含 `bin/quant-runtime-service.exe`、`config/runtime.json`、Contract、Calendar 與 Registry；staging 後會重新載入完整 Plan，外部路徑或 hash drift 會失敗。

## 審查與修正

Standards／Spec 雙軸審查的 2 項標準違反與 5 項 Spec 缺口均已收斂，包括 SCM seam 可替換性、繁體中文文件、Registry 語意、retry attempt、monitor occurrence、自包含 bundle 與 pre-dispatch start gate。

Standalone Windows bundle 首次執行另發現系統可能沒有 `Asia/Taipei` zoneinfo；已改成決策固定的 UTC+8 台北時區物件，重新 build 與實際 temp staging 通過。

## 驗證

- `CGO_ENABLED=0 go test -count=1 ./...`：通過。
- `go vet ./...`：通過。
- Windows amd64 cross-compile 與 standalone executable：通過。
- SCM read-only verify：`WIN32_OWN_PROCESS / Manual / Stopped / LocalService`，command line 精確匹配。
- 自包含 temp bundle staging：通過，manifest SHA-256 `16e06a2e8acc979f4c2509d16e650632039ff240b734c3444060d0db8774f41a`。
- Service binary SHA-256：`2f41b9236ebf9ecfab8474d3d25bd89fb135ec032d83317a9540cc0aec3457d8`。
- Deploy binary SHA-256：`f1feaa5e02e1c5254be7107fecb8ac5d8e145d0c456b04ee9d0021c448e160c8`。
- Repository audit：`run_id=941759e15603407b87ec3a46ec28ea96`，2752 checks，0 failures；143 筆歷史缺口維持既有非阻塞分類。
- SQL migration SHA-256 未改變。

完整驗證前曾有一次既有 `toolclient` fixture 的程序輸出讀取失敗；單測與套件重跑均通過，第二次完整測試也通過，未形成可重現 blocker。

## Phase 3c 前仍禁止

- 不得把候選 bundle apply 到 ProgramData。
- 不得啟動 Windows Service 或恢復既有交易 Automation。
- 不得宣稱 `runtime_verified`、`operational_ready` 或 Paper Canary。
- 仍須建立版本化 Operational Preflight、由非建置者執行正式同身分 Runtime Smoke、日盤／夜盤／跨午夜／故障 E2E，並處理與正式營運相關的 unresolved Tool Gaps。
- Live 維持關閉。
