# 方案：Paper 主機的映像與控制包改在研究機建置

狀態：**已核准**（2026-10-30 09:54 台北，決定卡「核准，照方案做」；決定記錄 `workspace/decisions/2026-10-30-build-on-research-host.md`）。本檔是 plan-change 方案，不授予任何 Paper／Live、Risk、Broker 權限，也不執行任何換版。

來源：2026-10-30 09:43（台北）Owner 說平日 06:00–14:30 不能建置「拖慢我們的開發進度」，要拿掉這個限制，並在決定卡選了「建置移到研究機」。

## 1. 目標與完成條件

一句話目標：Agent 任何時間（含盤中）都能為 `origin/main` 上的 commit 產出 Paper 主機可用的 arm64 Runtime 映像與控制包，而且建置不在 Paper 主機上吃記憶體與 CPU。

可觀察的完成條件：

1. 平日盤中，Agent 經研究機 Document 對一個 main commit 跑 `build-paper`，拿到 `image_id`、`platform: linux/arm64`、`bundle_sha256`、`source_sha`。
2. 同一時段經 Paper 主機 Document 跑 `import-release`，Paper 主機 `docker image inspect` 得到同一個 `image_id`，控制包解在 `/opt/aiql-host-control-<sha8>`，`agent-build.json` 與以前 `build-release` 的格式相同，之後 `install-control`／`upgrade-paired` 不用改就能用。
3. 匯入期間 Paper `status` 的交易 timers、Gate、容器健康不變。
4. Paper 主機上的 `build-release` 與 `build_window_closed` 從程式、範本、文件、測試一起移除。

不在目標內、維持不變：安裝控制包或換版時 **Paper 必須空手**（Go 端的檢查）；`install-control`、`upgrade-paired` 仍只執行 Owner 在對話中核准的那一次換版。

## 2. 已知事實

| 事實 | 來源 |
| --- | --- |
| 限制在 `deploy/host/aiql-agent-deploy` 的 `build-release`：平日 06:00–14:29 回 `build_window_closed`；理由是建置吃掉 t4g.small 大部分記憶體、跑 20–40 分鐘 | 該檔、`workspace/decisions/2026-10-29-agent-host-deploy.md` 第 2 項 |
| `install-control`、`upgrade-paired` 沒有時間窗，只核對 `build-release` 建出的控制包 sha256 | 同上 |
| 研究機 t3.xlarge **amd64**；Paper 主機 t4g.small **arm64** | `workspace/plans/2026-10-30-research-host.md` §2 |
| `build-runtime-image.sh` 已支援 `--platform linux/arm64`；`build-host-control.py` 已支援 `--arch arm64`（Go 交叉編譯） | 兩支腳本 |
| Dockerfile 的 Go 與前端 stage 用 `$BUILDPLATFORM`（原生速度）；UBI、zlib rpmbuild、pip、Host Broker 測試等 stage 是目標平台，跨架構時要 QEMU 模擬 | `deploy/container/Dockerfile` |
| 研究機 ↔ Paper 主機已有預簽網址傳檔模式（`transfers/` 前綴、固定 key、sha256 核對） | `workspace/decisions/2026-10-30-research-host.md` |
| 研究機的 stack 建立、一次性安裝與首次資料傳輸由另一個工作串負責，目前 `not_observed` | 同上「狀態」 |

`UNKNOWN`（第一次實機時核對，失敗就停）：

- QEMU 模擬下 arm64 建置要多久（估 40–90 分鐘）。
- 研究機的 Docker 有沒有 buildx 與 binfmt（`qemu-user-static`）；沒有就要 Owner 在研究機裝一次。
- `docker save` → `docker load` 後 `image_id` 是否不變（classic 與 containerd 映像儲存都應該不變；不同就拒絕匯入，不改用新 ID）。
- 兩個預簽網址放進一個 SSM 參數的長度（約 3–5 KB）。

## 3. 能力沿用盤點

| 能力 | 狀態 | 本方案 |
| --- | --- | --- |
| arm64 映像建置腳本、控制包交叉編譯 | 已實作未接線（只在 Paper 主機原生跑過） | 沿用 |
| 研究機入口 `aiql-research-entry`、Document `ai-quant-lab-research` | 已接線未部署 | 加一個動作 |
| 預簽網址傳檔（研究機 `upload-runs` 的 PUT、Paper 主機 `research-export` 的上傳） | 已接線未部署 | 同模式 |
| `aiql-agent-deploy` 的鎖、`bundle_dir` 核對、`agent-build.json`、no-downgrade | 已部署（10/29 起） | 沿用；`build-release` 換成 `import-release` |

## 4. 做法

**研究機 `build-paper <commit>:<request>`**（`deploy/research-host/aiql-research-entry`）

- commit 必須在 `origin/main`；`request` 是 base64url JSON，含兩個預簽 PUT 網址，只接受專案 bucket 的 `transfers/paper/builds/<commit12>/runtime-image.tar.gz` 與 `host-control.tar.gz`。
- 在獨立 worktree 跑 `build-runtime-image.sh --platform linux/arm64 --tag aiql-paper-runtime:<commit12>` 與 `build-host-control.py --arch arm64`；`docker save | gzip` 後上傳兩個檔案，回傳 `image_id`、兩個 sha256、`source_sha`。建置 log 留在研究機。
- 與 `prepare` 一樣先取消閒置關機，結束後只在沒有任何容器時重設；不碰 crypto 的東西。
- 研究機 Document 的 `allowedValues` 加 `build-paper`。

**Paper 主機 `import-release <commit>:<request>`**（`deploy/host/aiql-agent-deploy`，取代 `build-release`）

- 保留現有檢查：commit 在 `origin/main`、不早於上一次匯入、同時只跑一個建置或安裝。
- `request` 含兩個預簽 GET 網址（同上固定 key）、`image_id`、兩個 sha256。下載到 `/opt` 底下的暫存目錄，sha256 不符就刪除並拒絕。
- `nice`／`ionice` 下 `docker load`；映像檔 OCI index 指向的 manifest 的設定檔 digest 必須等於 `image_id`，載入後的本機 ID 必須等於該 manifest digest、各層等於設定檔的 `diff_ids`（2026-10-30 修訂：Paper 主機的 containerd 映像儲存 ID 是 manifest digest，見決定記錄）。控制包照現在的方式解到 `/opt/aiql-host-control-<sha8>`、換 `CONTROL_BUNDLE_SHA256`；`/opt/aiql-paper-build-<commit12>` 仍建 git worktree（只 checkout，不建置），讓 `upgrade-paired` 繼續從那裡拿 `paper-upgrade-request.py`。
- 寫出同格式的 `agent-build.json`（加 `built_on: research-host`）。不改 Paper，`paper_changed: false`。
- Paper 主機 Document：`build-release` 換成 `import-release`。

**Agent 的流程**：產生兩組預簽網址（PUT 給研究機、GET 給 Paper 主機，30 分鐘內有效）→ 開研究機 → `build-paper` → `import-release` → 刪掉 `transfers/paper/builds/<commit12>/`。之後照舊，換版仍等 Owner 核准。

**一起改**：`workspace/decisions/2026-10-29-agent-host-deploy.md` 第 1–2 項的修訂記錄（新決定檔 `2026-10-30-build-on-research-host.md`）、`docs/operations/paper-host.md`、`.claude/skills/deploy` 裡提到 `build-release` 或時間窗的地方、`tests/cloud/test_agent_deploy.py`、`test_deployment_contract.py`，以及研究機入口的測試。

## 5. 不做的事

- 不改「Paper 空手才能安裝」與換版核准規則。
- 不建映像倉庫（ECR），不改 IAM、bucket policy、主機角色。
- 不在研究機放任何秘密；不讓研究機碰 Paper 主機。
- 不保留 Paper 主機上的 Agent 建置當備案（取代即刪除）；研究機壞掉時，Owner 仍可照文件在 Paper 主機手動建置。

## 6. 風險

- **信任範圍變大（最重要）**：以前 Paper 主機只跑自己從 main 建的映像；改完後它跑研究機建的映像，而研究機與 crypto-quant-lab 共用 root。研究機被入侵就能換掉 Paper 的映像（映像在 Paper 主機上會拿到券商秘密）。sha256 只保證傳輸沒壞，不保證研究機誠實。我的建議是接受：研究機只有 Owner 與兩個專案的 Agent 能下指令、沒有對外服務，而能合併 main 的人本來就能在 Paper 主機取得 root。
- 研究機 QEMU 建置可能很慢；它不影響 Paper，只影響換版等待時間。
- 研究機同時跑研究容器時記憶體較緊（16 GiB）；建置時若有研究工作在跑仍允許，失敗就重跑。
- `docker load` 約 1 GB 寫入 Paper 主機磁碟，用 `nice`／`ionice` 降低影響；仍會短暫佔用 I/O。

## 7. 驗證

- `development` 階段：兩支腳本的單元測試（假 `docker`／`curl`／`git`，涵蓋網址、sha256、ID 不符、鎖、no-downgrade、Document 白名單），`go test ./tests/repositoryhygiene/...`。
- 改到 Paper 控制路徑（`aiql-agent-deploy`），完成前跑 `safety-reviewer`。
- 實機：第 1 節的完成條件 1–3，在平日盤中做一次，`status` 前後比對。

## 8. 需要 Owner 做的事（實作合併後）

1. 合併 PR。
2. 更新 stack `ai-quant-lab-paper-host`（Document 白名單）與研究機的 stack（`allowedValues`）。
3. 研究機的 arm64 模擬由 `build-paper` 自己以釘住 digest 的 `tonistiigi/binfmt` 重新註冊（研究機是 Amazon Linux 2023，註冊關機就消失），不需要 Owner 安裝。
4. Paper 主機要先裝一次含 `import-release` 的控制包。這一次只能用舊路徑：今天 14:30 後由 Agent 跑最後一次 `build-release`，Paper 空手時 `install-control`。

## 9. 估工

- Agent 開發：約 3 小時（兩支腳本、範本、測試、文件、safety-reviewer）。
- 等待：CI、Owner 更新兩個 stack 與合併；首次安裝要等 14:30 後與 Paper 空手。
- 首次實機建置時間 `UNKNOWN`（40–90 分鐘估計）。

## 10. Rollback

把 PR revert，Owner 更新 stack 回舊 Document，Paper 主機重新安裝舊控制包；研究機多出的 `build-paper` 動作與 bucket 裡的暫存檔可以直接刪。Paper 已載入的映像不刪（主機規則：不刪舊 Runtime 映像）。
