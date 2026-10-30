---
decision_schema_version: 1
decision_id: research-host-20261030
date: 2026-10-30
owner: Repository Owner
status: approved_for_research_host_commands
decision_source: On 2026-10-30 the Owner said in the project thread "我們有一台研究機" and "你規劃一下" (07:18–07:19 Taipei), merged PR #193, which carried the plan workspace/plans/2026-10-30-research-host.md (07:53 Taipei), and picked "兩邊一起改" on the idle-stop decision card (07:57 Taipei).
supersedes_in_part: agent-host-commands-20261028
authority_effect: no_change_to_paper_or_live_authority
investment_decision: false
risk_approval: false
execution_authorization: false
live_effect: none
---

# Agent 在共用研究機上跑探索研究

## Owner 決定（2026-10-30）

1. 研究機 `i-00a653885562dc4aa`（crypto-quant-lab 的 stack `cql-research-box`）的結果只算**探索證據**，地位等於本機探索。要進正式 Strategy Library 階段或暫定准入的凍結重跑，照舊只在 Paper 主機 Development 執行（`strategy-research`「升級邊界」不變）。
2. `workspace/decisions/2026-10-28-agent-host-commands.md` 第 2 項「查詢與研究」加入 Paper 主機的 `research-export <請求>` 與 `research-import <請求>`。其他各項與第 7 項「永不進白名單」不變。
3. Agent 對研究機的唯一入口是 `deploy/aws-research/template.yaml` 的 SSM Document `ai-quant-lab-research`，只執行 `deploy/research-host/aiql-research-entry` 的 `status`、`prepare`、`sync-data`、`run-tool`、`upload-runs`、`cleanup`。IAM 邊界的 `ssm:SendCommand` 放行清單加這份 Document 與研究機；Agent 也不能自建同名 Document。開機用 `ec2:StartInstances`（邊界原本就允許）；關機交給機器自己的閒置計時器，Agent 不停、不砍這台機器。
4. 自動關機兩個專案一起改（決定卡 D1）：兩邊的入口在工作開始時取消計時器，結束時**只在機器上沒有任何容器在跑**才重設 60 分鐘。crypto-quant-lab 那邊的修改在它自己的 repo 另開 PR。
5. 研究機上不放任何秘密，也不跑 Paper。研究容器沒有網路（`--network none`），只掛該批次的資料、Run 與輸出目錄。

## 方案的一處改變

方案 §4.2 原本用 bucket policy 讓兩台主機的角色讀寫 S3。實作改用 Agent 產生的**預簽網址**（presigned URL），每個網址只對應專案 bucket `ai-quant-lab-artifactbucket-rmywyeyqr838` 裡該批次的固定 key（`transfers/research/data/<批次>/data.tar.gz`、`transfers/research/runs/<批次>/runs.tar.gz`；`transfers/` 是 IAM 邊界允許 Agent 刪除的前綴，用完可以清掉），兩邊程式都只接受這個 bucket、這個前綴、這個批次。效果相同，但不必新建 stack、不改 bucket policy，Paper 主機與研究機的角色都不變。

## 效果

- Paper 主機多兩個子指令：`research-export` 只讀 Development 的 `workspace/data/market`；`research-import` 只把 `bt-<20 hex>.json` 複製進 Development container，已存在且內容不同的 Run 回報 `conflicting_runs`、不覆寫，再以 `backtest trial-history --import-existing` 寫入 append-only 的試驗紀錄。兩者都不碰 Paper、Live、Risk、Broker 或秘密。
- 生效需要 Owner：更新 stack `ai-quant-lab-paper-host`（Document 白名單）、`ai-quant-lab-codex-development-access`（IAM 邊界）、建立 stack `ai-quant-lab-research`、在 GitHub 加研究機的唯讀 deploy key，並在研究機做一次性安裝（`docs/operations/paper-host.md`「共用研究機」）；Paper 主機另需安裝含新子指令的控制包。

## 已知風險

- 同一個 Docker daemon 與 root：帳號與目錄分開只防誤操作。研究機永遠不放交易秘密，所以接受。
- SSM 參數的實際長度上限 `UNKNOWN`；2026-10-30 實測約 2.4 KB 的請求可以送出。送不出去時改用較短效期或由 Owner 在主機執行。
- 預簽網址會留在 Systems Manager → Run Command 紀錄，效期內可讀寫該批次的那一個物件；Agent 用短效期（30 分鐘內）。
- `prepare` 以 root 建置 `origin/main` 上的 commit：能合併到 main 的人等於能在研究機取得 root。main 只由 Owner 合併（`CLAUDE.md`），研究機上沒有交易秘密。
- 入口開始工作時的 `shutdown -c` 會取消機器上任何已排定的關機，包括 Owner 手動排的。crypto-quant-lab 的同一條規則（hauwei1108/crypto-quant-lab#102）合併並安裝前，crypto 的工作結束時仍會照舊重設計時器。
- SendCommand 的邊界無法把 Document 綁到單一主機；研究 Document 在有 `/usr/local/bin/aiql-agent-paper` 的主機上直接拒絕執行，Paper Document 在研究機上找不到 `aiql-agent-paper`。

## 狀態

- 2026-10-30：決定記錄、實作 PR 開立中。
- 2026-10-30 11:42–11:51 台北：Paper 主機以成對升級裝上含 `research-export`／`research-import` 的控制包（`ac30a5bb`）。第一次實際傳輸成功：`research-export` 22 個檔、204 MB，研究機 `sync-data` sha256 相符，`run-tool` 跑 `tx-prior-day-return-continuation@0.1.0` 產生 `bt-07fcfa3eef9f588b8b9b`，`upload-runs` 後 `research-import` 加入 Development 並寫入試驗紀錄（同時補進 6 個先前未匯入的既有 Run），沒有 conflicting_runs。用完已刪 S3 物件與研究機批次。SSM 參數實測約 2.4 KB 可送出。
