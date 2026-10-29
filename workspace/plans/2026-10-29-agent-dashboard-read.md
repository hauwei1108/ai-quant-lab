# 方案：Agent 以只讀指令 `dashboard-read` 讀 Paper 主機的 Dashboard 資料

狀態：**已核准**（Owner 2026-10-29 合併 PR #187），決定記在 `workspace/decisions/2026-10-29-agent-dashboard-read.md`。本檔不授予任何 Paper／Live、Risk、Broker 或部署權限。

來源：2026-10-29 Owner 在專案對話說「我覺得你需要有個方式能讓你自己 verify 你做的」，並在決定卡選「兩個都做」：(1) 本機截圖指令（PR #187，不需核准）；(2) 本方案的主機只讀指令。依 `workspace/decisions/2026-10-28-agent-host-commands.md` 第 7 項，擴大白名單必須另開方案由 Owner 核准。

## 1. 目標與完成條件

目標：Agent 不經 Owner、也不需 Google 登入，就能讀到 Paper 主機上 Dashboard 會顯示的同一份資料，用來核對數字，並在本機預覽中以真資料截圖。同時不取得寫入、下單、秘密或 shell。

可觀察的完成條件：

1. Agent 經 Document 執行 `dashboard-read /status`，取回主機 read API 的 JSON（Run Command `Success`）。
2. `dashboard-read` 帶白名單外的路徑、參數或非 GET 時被拒絕（`argument_invalid`），有測試證明。
3. Agent 用 `dashboard-read` 取回的 `/history/strategies`、`/history/performance`、`/history/trades`、`/portfolio/positions` 在本機預覽重播後，儀表板頁的截圖與主機資料一致。
4. Paper／Live 權限、Risk、Broker、`guard.py` 不變。

## 2. 現況（查 Git）

| 事實 | 來源 |
| --- | --- |
| Dashboard 資料由 Paper container 內的 read API 提供，只接受 GET，經 Unix socket `/srv/aiql/paper/read-api/dashboard.sock`（主機路徑）；Dashboard container 唯讀掛載這個目錄 | `cmd/quant-cloud-runtime/read_api.go`、`internal/papercontrol/container.go`、`deploy/host/aiql-dashboard-paper-run` |
| read API 的路由與參數已有白名單：`/status`、`/logs`、`/portfolio/positions`、`/portfolio/equity`、`/history/performance`、`/history/trades`、`/history/strategies`、`/history/day`、`/paper/session`；未知參數一律 400 | `internal/dashboard/handler.go` |
| read API 不帶任何秘密（子程序不繼承 container 的秘密） | `cmd/quant-cloud-runtime/read_api.go` 註解 |
| Agent 現在只能用 `status`、`timeline` 等指令，讀不到 Dashboard 的投影（每策略損益、持倉、權益） | `deploy/aws-host/template.yaml` `AgentPaperOpsDocument` |
| Google 登入尚未設定，Dashboard 不啟動；read API 由 Paper container 自己跑，不受影響 | `docs/operations/paper-host.md` |

## 3. 設計（最小必要）

- **新子指令** `aiql-agent-paper dashboard-read <path?query>`（`internal/papercontrol`）：
  - 參數必須是上表 9 個路徑之一，查詢參數只能是該路徑允許的鍵（`handler.go` 清單的子集；實作時發現 `internal/dashboard` 沒有可匯出的常數，所以在 `dashboard_read.go` 列一份，read API 仍自行驗證每個值），每鍵一次，值只含 `[A-Za-z0-9_.-]`。不符就 `argument_invalid`，不連 socket。
  - 對 `/srv/aiql/paper/read-api/dashboard.sock` 發一個 GET，10 秒逾時；輸出 `{"path","status","body"}` 一行 JSON。
  - Run Command 的 stdout 上限約 24,000 字元：body 超過 20,000 位元組時不截斷內容，改成分段讀取（`:part=N`，base64，每段附整份 sha256）。實作時發現一天的 `/history/day` 就有約 90 KB，只靠 `limit` 分頁不夠。
- **SSM Document**：`allowedValues` 加 `dashboard-read`，歸入「必須帶參數」那一列。`allowedPattern` 不變（`?`、`&` 不在允許字元內，`,` 也不在，所以查詢參數改用 `path:key=value:key=value` 形式傳入，由子指令轉成查詢字串）。
- **IAM**：不變（邊界已只放行這份 Document＋這台主機）。
- **本機重播**：`frontend/preview` 加一個 `replay` 模式，讀一個目錄裡 Agent 取回的 JSON 當作 API 回應；`node scripts/dashboard.mjs screenshot <out> --replay <dir>` 用它截圖。重播資料只放 Agent 的暫存目錄，不進 Repo（Runtime Evidence 不進 Repo）。
- **Decision**：新增 `workspace/decisions/2026-10-29-agent-dashboard-read.md`，在 10/28 白名單的「查詢與研究」類加入 `dashboard-read`；第 7 項「永不進白名單」不變。

## 4. 不做

- 不讓 Agent 登入 Dashboard 網頁、不動 OAuth、不開任何對外連線。
- 不加任何寫入或控制路徑；read API 本來就沒有。
- 不把真實資料存進 Repo 或專案檔案。

## 5. 風險

- 輸出會留在 Systems Manager → Run Command 紀錄：內容是 Paper 模擬帳戶的部位與損益，沒有秘密或券商帳號。
- read API 的記憶體上限是 192 MiB；Agent 的讀取和 Owner 開 Dashboard 共用同樣的併發上限（最多兩個同時投影），不會擠掉交易程序（read API 的 `oom_score_adj` 是 1000）。

## 6. 驗證

- `go test ./internal/papercontrol/...`：路徑／參數白名單、拒絕案例、過大回應。
- `node scripts/dashboard.mjs check`：重播模式不洩漏到 production artifact。
- 上線後：完成條件 1–3 實際執行一次，結果記入 Decision 的「狀態」。

## 7. Owner 要做的事

1. 合併本 PR（核准方案）。
2. 實作 PR 合併後，在 CloudFormation 更新 stack `ai-quant-lab-paper-host`，把新的 Document 版本上線（主機不會重開）。新的控制包由 Agent 經既有白名單 `build-release`／`install-control` 安裝。

估工：實作與測試約半天；Owner 端只有上面兩步。
