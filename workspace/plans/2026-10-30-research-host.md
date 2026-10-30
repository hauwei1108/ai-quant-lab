# 方案：在共用研究機上跑 ai-quant-lab 的策略研究

狀態：**已核准**（2026-10-30 合併 PR #193；D1 選「兩邊一起改」；決定記錄 `workspace/decisions/2026-10-30-research-host.md`）。本檔是 plan-change 方案，不授予任何 Paper／Live、Risk、Broker 或部署權限，也不改研究證據的資格規則。

來源：2026-10-30 Owner 在工作串「在研究機上研究策略」說「我們有一台研究機」、「你規劃一下」。前置方案 `workspace/plans/2026-10-27-aws-paper-host.md` §5 把這段（資料搬入、紀錄寫回、自動關機）留給下一份方案；`docs/operations/paper-host.md`「共用研究機」也寫明要先提方案。

## 1. 目標與完成條件

一句話目標：Agent 可以自己開機研究機、在 `aiql-research-` 容器裡用 Paper 主機抓好的市場資料跑探索回測，結果的試驗紀錄回到 Paper 主機 Development 的 append-only SQLite；研究機上沒有任何秘密，Paper 主機的交易不受影響，crypto-quant-lab 的研究不會被我們關機或拖慢。

可觀察的完成條件：

1. Agent 用一個 SSM 指令開機研究機、建出指定 commit 的 amd64 研究映像，回傳 `image_id` 與 `source_sha`。
2. 一批資料從 Paper 主機 Development 經 S3 到研究機，兩端的 manifest SHA-256 一致。
3. 在研究機跑一次 `backtest run`（現有 CLI、與 Paper 主機 `run-tool` 同一種請求格式），Run JSON 回到 Paper 主機，`backtest trial-history --import-existing` 寫入 `/var/lib/aiql/research-trials.sqlite3`，`trial-history --run` 查得到。
4. 研究跑超過 60 分鐘時機器不會關；全部結束 60 分鐘後自動關機（兩個專案都一樣）。
5. 上述期間 Paper `status` 的交易 timers、Gate、容器健康不變。

## 2. 已知事實（2026-10-30 以 AWS 唯讀查證）

| 事實 | 來源 |
| --- | --- |
| 研究機 `i-00a653885562dc4aa`：t3.xlarge x86_64、stopped、根磁碟 40 GiB gp3 加密；stack `cql-research-box`（crypto 的） | `DescribeInstances`、`DescribeVolumes` |
| 研究機角色 `cql-research-box`：`AmazonSSMManagedInstanceCore` + 只能 `s3:PutObject` 到 `cql-research-artifacts-…/runs/*`、`ssm-output/*`，拒絕 `cql-live` 參數 | `GetRolePolicy` |
| 自動關機：開機時 `cql-idle-stop.service` 跑 `shutdown -h +60`；crypto 的 `cql-ssm-entry` 每個工作取消再重設計時器。只有 crypto 的工作會重設 | `cql-research-box` template |
| crypto 用 SSM Document `CQL-Research` 下指令、deploy key 拉 repo | 同上、`ListDocuments` |
| Paper 主機 `i-03f68dda93a361e03`：t4g.small arm64；角色只有 `AmazonSSMManagedInstanceCore`，**沒有 S3 權限** | `GetInstanceProfile` |
| 我們的 bucket `ai-quant-lab-artifactbucket-rmywyeyqr838`（ap-east-2）仍在，目前 repo 只在 IAM 參數提到它 | `ListBuckets`、`grep` |
| Agent 的 IAM boundary 只放行 `ai-quant-lab-agent-paper-ops` 對 Paper 主機的 `ssm:SendCommand` | `deploy/aws-access/codex-development-access.yaml` |
| 試驗紀錄：Development 的 `backtest run` 寫 `/var/lib/aiql/research-trials.sqlite3`；`trial-history --import-existing` 會把 `workspace/backtests/runs/bt-*.json` 補進去 | `tools/backtest/CLI.md`、`tools/backtest/bin/backtest.py` |

`UNKNOWN`：Paper 主機 Development 的 `workspace/data` 有多大；Paper 主機有沒有裝 `aws` CLI；crypto 的 `cql-ssm-entry` 開始工作時是否檢查別人的容器；t3.xlarge 在 ap-east-2 的單價（這次價格查詢的憑證失效）。

## 3. 能力沿用盤點

| 能力 | 狀態 | 本方案 |
| --- | --- | --- |
| 研究機帳號 `aiql-research`、目錄 `/opt/ai-quant-lab-research` | 已實際觀察（文件寫已建立；未再查證） | 沿用 |
| amd64 映像建置 `scripts/build-runtime-image.sh --platform linux/amd64` | 已實作未接線（研究機沒跑過） | 沿用 |
| `run-tool` 請求格式（`{"schema_version":1,"tool":…,"arguments":[…]}`） | 已實際觀察（Paper 主機） | 研究機用同一格式 |
| `backtest trial-history --import-existing` | 已實作未接線（沒有跨機器來源） | 沿用為寫回入口 |
| Paper 主機與 S3 之間的搬運 | 尚未實作 | 新增（§4.2） |
| 研究機的指令入口與自動關機協調 | 尚未實作 | 新增（§4.3、§4.4） |

## 4. 設計（最小必要）

### 4.1 研究機的定位

- 研究機的結果是**探索證據**，地位等於現在的「本機探索」：可以淘汰、分類、決定值不值得補證據。
- 要進 Strategy Library 正式階段或暫定准入的**凍結重跑**，照舊只在 Paper 主機 Development 跑（`strategy-research`「升級邊界」不改）。
- 研究機上不放 Shioaji、FinMind、OpenAI、Dashboard 任何秘密，也不跑 Paper（不變）。

### 4.2 資料進、紀錄回：經我們自己的 S3 bucket

> 實作時改用預簽網址取代 bucket policy，見 `workspace/decisions/2026-10-30-research-host.md`「方案的一處改變」。

只用 bucket policy 授權，**不改 crypto 的 stack，也不改 Paper 主機 stack 的角色**（同帳號內，資源政策單獨放行即可）。新 stack `ai-quant-lab-research-link`（Owner 在主控台建立）只放這份 bucket policy：

| 前綴 | Paper 主機角色 | 研究機角色 `cql-research-box` |
| --- | --- | --- |
| `research/data/` | PutObject | GetObject |
| `research/runs/` | GetObject | PutObject |

物件 30 天自動刪除（lifecycle）；它們只是搬運中的副本，正式紀錄在 Paper 主機 SQLite。

Paper 主機 `aiql-agent-paper` 新增兩個白名單動作（Agent 可直接下）：

- `research-export <batch-id>`：把 Development 的 `workspace/data/market` 打包、寫 manifest（每檔 SHA-256），上傳到 `research/data/<batch-id>/`。只讀 Development，不碰 Paper／Live。
- `research-import <batch-id>`：下載 `research/runs/<batch-id>/`，逐檔核對 manifest，放進 Development 的 `workspace/backtests/runs/`，再在 Development container 跑 `backtest trial-history --import-existing`。已存在的 Run 不覆寫（現有行為）。

### 4.3 研究機的指令入口

- 新 SSM Document `ai-quant-lab-research`，只執行隨 repo 安裝的 `/opt/ai-quant-lab-research/bin/aiql-research-entry`。動作：`status`、`prepare <commit>`（fetch 並建 `aiql-research-runtime:<sha>`）、`sync-data <batch-id>`、`run-tool <請求>`（容器 `--memory 8g --cpus 2`，不掛任何秘密）、`upload-runs <batch-id>`。`argument` 字元限制同 Paper 主機。
- 拉 repo 用唯讀 deploy key（同 crypto 的做法），只有公鑰離開機器。
- Agent 的 IAM boundary 加兩條：這份 Document 對研究機的 `ssm:SendCommand`，以及研究機的 `ec2:StartInstances`。不給 Stop／Terminate（關機交給機器自己）。

### 4.4 自動關機：兩個專案共用一套「有沒有人在跑」

現在只有 crypto 的工作會重設 60 分鐘計時器。我們的工作若只取消、結束再重設，可能在 crypto 的長工作跑到一半時讓機器 60 分鐘後關掉，反之亦然。

做法：兩邊的入口在工作開始時 `shutdown -c`；結束時**只在沒有任何帶 `research-job` label 的容器還在跑時**才重設 `shutdown -h +60`。我們的容器加這個 label；crypto 那邊要在 `cql-ssm-entry` 加同一個檢查並給它的容器加 label（crypto repo 的一個小 PR，§6 D1）。

## 5. 不納入

- 研究機跑凍結重跑或任何正式 Qualification（規則不變）。
- 在研究機抓 FinMind 或任何需要金鑰的資料。
- 改研究機機型、磁碟、Security Group 或 crypto 的其他設定。
- 新的研究排程；研究仍由工作串按需啟動。

## 6. 需要 Owner 決定

- **D1 自動關機怎麼協調**：(a) 兩邊入口都改成「沒有人在跑才重設」（建議；要 crypto repo 一個小 PR）；(b) 只改我們這邊，接受 crypto 長工作偶爾被我們的重設提早關機的風險。可逆：兩者都只是腳本。
- **D2 權限擴張**：Agent 的 IAM boundary 加研究機的 SendCommand（限這份 Document）與 StartInstances。這是權限擴張，要 Owner 在主控台更新 `ai-quant-lab-codex-development-access` stack。不做的話，每次開機和下指令都要 Owner 自己操作。
- **D3 deploy key**：Owner 在 GitHub → Settings → Deploy keys 加研究機產生的唯讀公鑰（同 crypto）。

## 7. 驗證

- 單元測試：entry 腳本的參數檢查、label 判斷；`research-export`／`research-import` 的 manifest 核對與「不碰 Paper」的保護（`papercontrol` 現有測試樣式）。
- 改到 Paper 控制（新增主機動作），完成前跑 `safety-reviewer`。
- 實機：照 §1 的 1→5 依序走一次，用一個已淘汰策略的舊 Config 當試跑（結果不使用）。

## 8. 估工

- Agent 開發：約 1 個工作天（bucket policy stack、SSM Document、entry 腳本、兩個 Paper 主機動作、測試、文件）。
- Owner 操作：主控台 3 次（建 `ai-quant-lab-research-link`、更新 IAM stack、加 deploy key），加一次 Paper 主機控制包更新（照 `docs/operations/paper-host.md`「更新 Host 控制包」，需要 Paper 盤後暫停空手）。
- 費用：研究機按開機時數計費，閒置 60 分鐘自動關機；S3 只有搬運中的副本。單價 `UNKNOWN`，以 Cost Explorer 為準。

## 9. Rollback

刪 `ai-quant-lab-research-link` stack 與 SSM Document、把 IAM stack 參數改回、移除研究機上的 `/opt/ai-quant-lab-research/bin` 與 `aiql-research-` 映像；Paper 主機的兩個動作隨下一版控制包移除。已匯入 SQLite 的試驗紀錄是 append-only，保留。
