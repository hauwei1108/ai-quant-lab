---
paths:
  - "deploy/**"
  - ".github/workflows/**"
  - ".dockerignore"
  - "scripts/release-scope.py"
---

# 部署與 CI

## 部署

- 正式部署在 Paper 主機執行（程序見 `deploy` skill 與 `docs/operations/paper-host.md`）。沒有部署 workflow，合併 PR 或 push 都不會部署。Agent 經 SSM 指令單 `ai-quant-lab-agent-paper-ops` 執行 Owner 專屬清單以外的主機動作（`workspace/decisions/2026-10-30-agent-host-max-allowlist.md`），預設由 `host-command.yml` 送出（`workspace/decisions/2026-11-06-github-host-command.md`），AWS 連接器為備援。Paper 階段 Agent 可以自己做哪些動作（查狀態、空手時解鎖並重開排程、收盤後換版、換版失敗的收尾、清硬碟、`heal`、更新指令單）、各自的條件與生效時間、哪些先問、哪些只有 Owner 能做，以 `workspace/decisions/2026-11-12-paper-stage-agent-authority.md` 為準；不符合條件、或該項還沒生效的換版與解鎖先問 Owner。Owner 專屬的動作（Live、秘密等）只寫出精確指令與預期結果，由 Owner 執行。
- 只部署已整合並通過驗證的批次：已合併進 `main` 的精確 commit，而且與變更相稱的測試由做部署的 session 在這個 commit 上跑過並通過，不等 GitHub Actions；GitHub Actions 已經對這個 commit 回報失敗時，先查明原因並修好（Paper 階段的規定，`workspace/decisions/2026-11-12-paper-stage-agent-authority.md` 第六節第 6 條；開 Live 前重新檢討）。失敗時先核對原始錯誤、實際部署版本（exact image ID）與復原狀態，建立可重現的目標驗證後才重試。不得只換 Release ID，也不得連續部署猜測性的修正。
- 如果問題只能在正式環境辨別，先寫下單一待驗假設、成功與失敗的訊號，以及安全的復原方式，再部署一次。
- 同類失敗重複出現或耗時超出預估時，停下來重估最短路徑，並回報主目標還差什麼；逾時不算完成。
- Live skeleton 只由 Owner 在主機以 `aiql-agent-paper stage-live` 重建，永不啟動。首次 Live 與實際入金只由 Owner 親自操作；不得新增啟動 Live 的程式路徑。
- 排程（timer）變更的程序見 `deploy` skill 的 `references/schedules.md`。改變排程時間或頻率是 Owner 決定。
- 部署過程需要暫停 Paper 時，依 `paper-ops` skill 記錄 `paper_was_active` 並在同一任務恢復 Paper；Go 編排器（`internal/papercontrol`）在成功、已知失敗、終態不明與 `KeepPaused` 時的實際行為見 `.claude/rules/paper-runtime.md`。

## Workflow

- GitHub Actions 只做驗證：`repo-guard`、`paper-switch-check`（Paper Day Check）、`dashboard-check` 與 `paper-validation`；唯一的例外是 `host-command`，它以 OIDC 角色 `ai-quant-lab-github-host-command` 對三台主機送現有的固定動作 Document，並為 Paper 換版的兩個搬檔動作（`build-paper-upload`、`import-release-from-build`）簽 `transfers/paper/builds/` 下的 S3 預簽網址（`workspace/decisions/2026-11-20-github-build-transfer.md`），權限與邊界見 `deploy/aws-access/github-host-command-role.yaml`。`repo-guard` 的 `image-build` job 在映像建置輸入改變時以 `docker buildx build --platform linux/amd64 --target runtime` 建置 Runtime 映像，不 push、不登入任何 registry；只改 workflow 檔不算建置輸入。除 `host-command.yml` 外，不得新增可部署、可取得雲端憑證或可遠端控制 Paper 主機的 workflow；`host-command.yml` 本身不得取得其他角色、不得送 Document 以外的指令；它的 `host=home` job 在家用主機的自架 runner 上只能執行 `sudo /usr/local/bin/aiql-agent-host-command`（白名單同 Document，`workspace/plans/2026-12-03-home-host-migration.md`）。`.claude/hooks/guard.py` 的 `WORKFLOWS` 表分類每個 workflow 檔，新增檔要先在那裡分類。
- 為節省 Actions 分鐘數：`repo-guard`、`paper-switch-check`、`dashboard-check` 的 `push` 只在 `main` 觸發，分支改由 `pull_request` 檢查；同一 PR 的新 push 取消舊的執行，`main` 每個 commit 保留自己的執行。`paper-switch-check` 在 push／pull_request 時不重跑 `go-check` 已涵蓋的 Go test 與 vet。只改紀錄或文件（`docs`、`workspace/plans`、`workspace/releases`、`workspace/logs`、`workspace/tool-gaps`、`.claude`、根目錄說明檔、`repo-guard.yml` 以外的 workflow 檔，以及沒有被其他檔以資料引用的 Decision）時，`go-check` 照常回報但跳過 Go build、vet 與 test；`repo-guard` 只有在變更全落在不被其他檔讀取的文字（`docs/architecture`、`docs/dashboard`、`workspace/plans`、`workspace/logs`、`workspace/tool-gaps`、`workspace/README.md`、根目錄 `README.md`、`CONTEXT.md`）時整個不跑，靠本機 commit gate 的 hygiene 測試與秘密掃描；其他變更 `repo-guard` job 每次都跑。新增會被測試讀取的文件路徑時，要把它移出 `repo-guard.yml` 的 `paths-ignore`。新增 Go 測試會讀的路徑時，要把它移出 `go-check` 的 `inert` 清單。
- Workflow 不得取得或傳遞交易秘密；這些秘密只在主機依 `rules/security.md` 注入。
- 改到 Host 控制面（`internal/papercontrol`、`cmd/quant-paper-control`、`deploy/host`）或其他 Paper 控制路徑時，回報完成前執行 `safety-reviewer`；其他 workflow 修改靠測試與 `repo-guard`。
- 腳本與 workflow 不得使用 `claude -p --bare`，因為它會跳過 hook 與 `CLAUDE.md`。

## 映像與開發治理分離

- `.dockerignore` 排除 `.claude`；Dockerfile 不得 COPY `CLAUDE.md` 或 `.claude`。Runtime 不得依賴開發治理文字。`tests/harness/test_image_separation.py` 會檢查這一點。
- Dockerfile 建置階段在 `COPY . .` 之後執行的 Python 測試只能讀取建置 context 內的檔案（Repository 扣掉 `.dockerignore`），不得讀取 `.claude/`。Host 控制面（`internal/papercontrol`）不在映像內，它的候選隔離由 `go test ./internal/papercontrol` 證明。
- `scripts/release-scope.py` 把 `.claude/` 與 `CLAUDE.md` 歸為 `documentation_or_test`；不得改回或引入 `.agents/`。
