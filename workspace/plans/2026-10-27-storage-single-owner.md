# 方案：Runtime 儲存改成「一個資料庫一個主人」（對照 Freqtrade）

狀態：**實作中**（Owner 2026-10-27 合併方案 PR #148；D1 選 B：Dashboard 改走讀取 API；D2 選「做」：只由 Go 套用正式檔 migration）。決定紀錄見 `workspace/decisions/2026-10-27-storage-single-owner.md`。本檔只是 plan-change 方案，不授予任何 Paper／Live、Risk 或部署權限。

來源：Owner 2026-10-27 問「storage 的設計可不可以也學 Freqtrade」。直接起因是同日新 AWS Paper 主機的 `prepare-daily` 失敗：候選容器以唯讀掛載直接開 `runtime.sqlite3`，SQLite 回 `unable to open database file (14)`。該單一案例由「規劃台股實盤機搬回 AWS」工作串以 `VACUUM INTO` 快照修正，本方案不重做，只把它推廣成規則。

## 1. 目標與完成條件

一句話目標：每個 Runtime SQLite 檔只有一個主人容器能開啟；主人以外的程式（Host 控制面、候選與驗收容器、Dashboard）只透過「主人提供的讀取 API」或「主人產生的一致快照」取得資料，不再直接開正式檔。

可觀察的完成條件：

1. 下表（§2.2）每一個「主人以外直接開檔」的位置都改走快照或 API，沒有例外；Dashboard 容器不再掛載 `<paper>/runtime`；程式中不再有其他位置把 `<paper>/runtime` 掛進主人以外的容器，或在 Host 上 `sql.Open` 正式 Runtime 檔。
2. Repository hygiene 測試擋住新的違規（新增掛載 `<paper>/runtime`、Host 端開啟正式 Runtime 檔），不設例外。
3. 在正式檔沒有 `-wal`／`-shm`、主人容器停止或正在寫入時，候選準備、隔離驗收與 repair 讀帳本都能取得一致資料或以明確錯誤碼 fail closed，不再出現 `(14)`；有自動測試重現這三種情況。
4. 主機實測：下一次 `prepare-daily` 與隔離驗收在新主機成功；Dashboard 經 Paper 容器的讀取 API 取得資料，`/healthz` 為 `data_source=available`，各頁回應與改版前相同（同一 schema_version 2 契約）。Owner 主機跑之前記為 `not_observed`。
5. 交易路徑（Risk、Broker、Execution、取消／歸零／Reconcile 的 `docker exec` 入口）行為不變。

## 2. 現況

### 2.1 已知事實

| 事實 | 來源 |
| --- | --- |
| 正式 Paper 資料是兩個 SQLite：`runtime.sqlite3`（事件鏈、release、cycle、alert 等 11 張表）與 `operation-log.sqlite3`（逐筆營運紀錄） | `tools/ops/migrations/*.sql`、`internal/operationlog/operationlog.go:143` |
| 兩者都是 WAL 模式。WAL 檔要唯讀開啟，必須 `-shm` 已存在或可建立；唯讀掛載下且沒有程式持有連線時一定失敗（SQLite 3.22 起的規則） | `opsruntime.go:196`、`operationlog.go:141`；10/27 主機重現 |
| 主人容器 `aiql-operational` 內有常駐 `serve`，加上 Host 以 `docker exec` 啟動的大量一次性程序（Go `quant-cloud-runtime` 與 Python `ops.py`），都以讀寫方式開同一個檔，靠 `BEGIN IMMEDIATE`＋`busy_timeout` 排隊 | `internal/papercontrol/*.go` 約 30 處 `--db /var/lib/aiql/runtime.sqlite3` |
| Schema migration 有兩套執行器：Go `applyAndVerifyMigrations` 與 Python `apply_migrations`，讀同一個 `tools/ops/migrations/`；兩邊都會 append 事件鏈 | `opsruntime.go:508`、`ops.py:2619`、`ops.py:2715` |
| Dashboard 容器以唯讀掛載直接讀兩個正式檔，靠 runner 先在 Paper 容器內開一次讓 `-shm` 出現；Paper 容器停止時 Dashboard 本來就讀不到 | `deploy/host/aiql-dashboard-paper-run`、`2026-10-20-dashboard-freqtrade-redesign.md` |
| Host 控制面本身大多數讀取已經是「問主人」：`docker exec` 進 Paper 容器跑 CLI 拿 JSON | 同上 |

### 2.2 主人以外直接開正式檔的位置

| 位置 | 誰開 | 方式 | 狀態 |
| --- | --- | --- | --- |
| `papercontrol/candidate_daily.go:171` | 每日候選容器 | 唯讀掛載整個 runtime 目錄 | 10/27 失敗；分支 `claude/project-thread-sxq955`（commit 60bfd11）已改用快照 |
| `papercontrol/capability_rehearsal.go:134`（`isolatedRunArguments`）與 `:443` | 隔離驗收／離峰選擇演練容器 | 唯讀掛載整個 runtime 目錄，直接開 `/run/aiql-source/runtime.sqlite3` | 同一失敗模式；同一分支已改用快照 |
| `papercontrol/repair.go:315` `repairLedger` | Host 控制面程序 | `mode=ro` 直接開正式檔 | Host 有寫權限所以能建 `-shm`，會在正式檔旁留下 root 擁有的 `-shm` 風險 `UNKNOWN` |
| `aiql-dashboard-paper-run` | Dashboard 容器 | 唯讀掛載 runtime 目錄（兩個檔） | 靠 `-shm` 前置動作；常駐讀者 |
| `container.go:236` | Host | 只檢查 `-wal`／`-shm` 檔是否存在，不開檔 | 不算違規 |

`research-trials.sqlite3`（development 擁有，rollback journal、批次寫完才讀）與每次演練自建的 `portfolio-*.sqlite3`、`replays/*.sqlite3` 不是正式 Paper 檔，不在本方案範圍。

## 3. 對照 Freqtrade

| 面向 | Freqtrade | 我們現在 | 本方案 |
| --- | --- | --- | --- |
| 一個 bot 幾個資料庫 | 一個（live 與 dry-run 分檔） | Paper 兩個、Live 一個骨架，環境已分檔 | 不變 |
| 誰寫 | 只有 bot 那一個程序 | 主人容器內多個程序、兩種語言 | 只有主人容器內的程序；migration 只由 Go 執行（D2） |
| 其他程式怎麼讀 | FreqUI、Telegram 走 bot 的 REST API；離線分析用工具讀檔 | Host 多數走 `docker exec` CLI（≈API）；候選容器、驗收容器、repair、Dashboard 直接開檔 | 一次性讀者走快照；Dashboard 走讀取 API |
| API 在哪 | 與 bot 同一程序，對外開 HTTP | 無 | Paper 容器內 `serve` 只開 Unix socket，不開網路埠 |
| Schema 遷移 | bot 啟動時自己做 | 兩套執行器 | 一套（D2） |

不借的部分：Freqtrade 的 API 與交易同一程序且對外開埠；我們的 Paper 容器握有 Broker socket，對外面向網路的 OAuth、靜態頁、CSP 繼續留在 Dashboard 容器。也不把所有寫入收進單一常駐程序：取消、歸零、Reconcile 必須在 `serve` 壞掉時仍能用 `docker exec` 執行（`2026-10-21-architecture-review-remediation.md`），多程序寫入保留，以 SQLite 鎖排隊。

## 4. 設計

### 4.1 主人規則

- `runtime.sqlite3` 與 `operation-log.sqlite3` 的主人是該環境的 Runtime 容器（Paper：`aiql-operational`；Live 骨架：自己的容器）。只有在主人容器內執行的程序可以開它們。
- 主人以外需要資料時只有兩條路：
  1. **快照**：一次性、可以晚幾秒的讀取（候選準備、隔離驗收、repair）。
  2. **讀取 API**：常駐、要新鮮的讀取（Dashboard，見 §4.4）。
- 規則由 `tests/repositoryhygiene` 的新測試強制：掃 `internal/`、`deploy/` 中把 `<paper>/runtime`、`/var/lib/aiql` 掛進其他容器，或 Host 端開啟 `runtime.sqlite3`／`operation-log.sqlite3` 的程式；不設例外。

### 4.2 快照

- 沿用 AWS 主機工作串已寫好的 `internal/papercontrol/sqlite_snapshot.go`（`canonicalSnapshot`／`snapshotSQLite`：以 `mode=ro` 連線 `VACUUM INTO` 到 `<root>/sqlite-snapshots/`，0440 root:10001、rollback journal，`release()` 刪除），不另寫一份。候選準備與隔離驗收已在該分支改用；本方案只補剩下的呼叫者。
- 快照取得失敗（主人停止、`busy`、空間不足）回明確錯誤碼，不退回直接讀正式檔。
- 本方案還要改的呼叫者：`repairLedger`（改為在主人內查詢或讀快照，由實作時依測試選較短者）。
- 快照不是證據：用完即刪，不進 Repo。

### 4.3 Migration 與寫入者（D2，Owner 已選「做」）

- 正式檔的 schema 只由 Go Runtime（`serve --initialize-if-missing` 或明確的 migrate 指令）套用；Python `ops.py` 遇到 schema 版本不符時 fail closed，不自己 migrate。開發與測試用的新資料庫仍可由 Python 建立。
- Python 繼續寫它現在寫的表（release、QA plan、cycle 等），事件鏈 hash 規則已有 Go 驗證覆蓋；把這些寫入搬到 Go 不在本方案（見 §6）。

### 4.4 Dashboard 讀取 API（D1-B，Owner 已選）

- Paper 容器的 `serve` 在主人容器內執行現有 `internal/dashboard` 的讀取模型（證據快取、增量驗證、鏈失效紀錄），以 GET-only JSON 在 Unix socket 提供，路徑放在 runtime 目錄以外的專用目錄（例如 `<paper>/read-api/`），由 Dashboard 容器唯讀掛載。不開 TCP 埠，不新增 inbound。
- 讀取模型的程式邏輯與 schema_version 2 契約不改，只搬家；`frontend/contract` 不需改。
- Dashboard 容器保留 OAuth、靜態頁、CSP、資源上限，`/api/*` 轉送到 socket；不再掛載任何 SQLite。`research-trials.sqlite3`（development）維持現狀。
- 讀取 API 只能讀：以唯讀連線（`query_only`）開檔，沒有寫入路由，不碰 Broker socket。
- 資源：讀取模型在 `serve` 內設獨立記憶體預算與同時請求上限，超過回 503，不影響交易程序；具體數值實作時依目前 Dashboard 的 `cache_budget` 與 `--memory` 換算，寫在 diff 中。
- `serve` 壞掉或 Paper 容器停止時 Dashboard 回 `dashboard_unavailable`（與今天相同）；取消、歸零、Reconcile 不經 `serve`，不受影響。
- 發布：需要一次 Paper Release（image 內 `serve` 改變）與一次 Dashboard Release（runner 與 image 改變），先 Paper 後 Dashboard；回退時 Dashboard 回前一版仍可直接讀檔。

## 5. Owner 決定紀錄

### D1：Dashboard 怎麼讀（已決定：B）

Owner 2026-10-27 在本工作串選 B。以下保留當時的選項與代價供查。


- **A（建議）：維持直接唯讀讀檔，列為唯一明文例外，補強前置動作。** `serve` 常駐持有一條唯讀連線，讓 `-shm` 在 Paper 容器運作期間一直存在；runner 的前置動作保留作保險。代價：不是純 Freqtrade；Paper 容器停止時 Dashboard 讀不到（這是今天就有的行為，不變）。工作量小（約半天）。可逆。
- **B（Freqtrade 式）：Paper 容器內 `serve` 以 Unix socket 提供現有 GET-only 讀取 API，Dashboard 容器改成轉送。** `internal/dashboard` 的讀取模型與快取整包移到 Paper 容器執行，Dashboard 容器只留 OAuth、靜態頁、CSP。好處：真正只有一個主人，Dashboard 不再需要掛載資料庫。代價：讀取模型的 CPU／記憶體改算在握有 Broker socket 的 Paper 容器內，要另設上限；Dashboard 發布與 Paper Release 綁在一起；約 2–3 天開發加一次 Paper Release 與 Dashboard Release。可逆（保留舊 runner 一個版本內回退）。

當時建議 A：今天出事的都是「一次性讀者」，快照就能根治；Dashboard 已經能穩定讀，換成 B 的主要收益是概念一致，卻讓交易容器多承擔網頁讀取負載。

### D2：Python 停止自己 migrate 正式檔（已決定：做）

Owner 2026-10-27 在本工作串回覆「要」。


- **做（建議）**：避免兩套 migration 執行器將來各自演化。半天內。
- **不做**：維持現狀，兩邊讀同一份 SQL，靠 hash 比對防漂移。

## 6. 不納入

- 合併 `runtime.sqlite3` 與 `operation-log.sqlite3`。
- 把所有寫入收進單一常駐程序、或把 `ops.py` 的寫入改寫成 Go。
- 改用 PostgreSQL 或 ORM；改事件鏈、hash 規則或 schema。
- Live 骨架、Risk、Broker、Execution 的任何行為。
- development 的研究資料庫與演練用暫存資料庫。

## 7. 驗證

- Dashboard：既有 `internal/dashboard` 測試（含 golden）全部經 socket 路徑通過且不改預期值；`node scripts/dashboard.mjs check`。
- 單元／整合測試：快照在「正式檔無 `-wal`／`-shm`」「主人停止」「寫入中」三種情況的結果；hygiene 測試對違規範例會失敗。
- `go test ./internal/papercontrol/... ./internal/opsruntime/... ./internal/cloudruntime/...`、`go test ./tests/repositoryhygiene/...`、`python -B -m unittest discover -s tools/ops/tests`（D2）。
- 會動到 Paper 控制，完成前跑 `safety-reviewer`。
- 主機：需要一次 Paper Release（Host 控制包＋image）。之後跑 `prepare-daily`、隔離驗收、Dashboard `/healthz`；交易日行為 `not_observed` 直到實際交易日。

## 8. 估工

| 項目 | Agent 開發 | 等待 |
| --- | --- | --- |
| repair 改用快照或主人查詢 | 約 2–3 小時 | CI |
| hygiene 測試 | 約 2 小時 | CI |
| D1-B Dashboard 讀取 API | 約 2–3 天 | Paper＋Dashboard Release |
| D2 | 約半天 | 同一次 Release |

`UNKNOWN`：正式資料量成長後 `VACUUM INTO` 的耗時（新主機目前 180 KB，舊主機的量未量）。

## 9. Rollback

全部是程式與部署變更，不改 schema、不改資料。回到前一個 Paper Release 即恢復直接讀檔；快照目錄可直接刪除。
