# 方案：Paper 主機改放 AWS 台北（ap-east-2）的專用 EC2

狀態：**已核准**（Owner 2026-10-27 合併 PR #137，D1–D4 採建議選項），決定記在 `workspace/decisions/2026-10-27-aws-paper-host.md`。本檔不授予任何 Paper／Live、Risk 或部署權限。

## 1. 目標與完成條件

一句話目標：讓 Owner 依 Repo 文件，在 ap-east-2 的一台 ai-quant-lab 專用 EC2 上從零裝好並恢復 Paper；加密貨幣專案的機器與設定完全不動；兩個專案共用研究機時各用自己的帳號與目錄。

可觀察的完成條件：

1. Repo 有版本化的 Decision（2026-10-27）記錄這次改變，並修訂 2026-10-22 決定的「本機」部分；一份最小 CloudFormation 範本與 EC2 主機操作文件進 `main`，CI 全綠。
2. EC2 上 `sudo aiql-agent-paper status` 顯示 Paper running healthy、Live skeleton stopped、Host Broker active；`validate-shioaji` 回報可用；從主機確認出口 IP 是 Elastic IP，且地理位置為台灣。
3. `migrate-daily <release-id>/paused-validation-YYYY-MM-DD` 成功後再一般切換，`workspace/releases/paper-current.yaml` 更新為 `installed: true`。
4. 第一個完整交易日：`not_observed`，直到真的跑過。

## 2. 已知事實

| 事實 | 來源 |
| --- | --- |
| 2026-10-22 決定 Paper 改在 Owner 自己的 Linux 主機跑，Owner 已撤掉本專案的 AWS 服務 | `workspace/decisions/2026-10-22-aws-decommission-and-local-paper.md` |
| 「B8 本機版」重構已完成：Paper 可在任何 Linux + systemd + Docker（amd64 或 arm64）主機上從零安裝，不依賴任何 AWS 服務；唯一控制面是 Owner 在主機以 root 執行 `aiql-agent-paper` | `docs/operations/local-paper-host.md`、commit `49ff4ce`…`9955c59` |
| Shioaji wheelhouse 已有 arm64 鎖定檔 | `deploy/host-broker/wheelhouse-arm64.sha256` |
| 舊 AWS 範本：預設 t4g.small、根磁碟 gp3 40 GiB、資料磁碟 gp3 20 GiB 掛 `/srv/aiql`、Security Group 無 inbound、SSM 登入、Elastic IP、DLM 每日快照留 7 份 | `git show 49ff4ce^:deploy/aws/template.yaml` |
| 2026-10-27 Owner 選「台股自己開一台實盤機，研究機兩專案共用」（說「好的 那就這樣規劃」） | 專案對話，2026-10-27 |
| 加密貨幣實盤機 `i-0505322df6b72ab44`（t4g.medium，約 US$28.4／月，EIP 43.212.198.175 在 Bitget 白名單）；研究機 `i-00a653885562dc4aa`（t3.xlarge 16 GB，閒置 60 分鐘自動關機，手動觸發） | Owner 轉述 crypto-quant-lab 紀錄，**尚未以 AWS 唯讀查證** |

`UNKNOWN`：舊 AWS 上 Paper 實際用的機型與記憶體高峰；研究機的自動關機怎麼判斷「閒置」；研究機磁碟大小；ap-east-2 的實際單價（AWS 價格查詢工具這次憑證失效）；AWS 台北 EIP 在 Shioaji 眼中是否算台灣 IP。

## 3. 核心設計：把 EC2 當成「一台 Linux 主機」

本機重構已經把 Paper 做成跟雲無關。最短路徑是**沿用本機安裝流程，EC2 只提供機器、網路、磁碟與快照**，不恢復舊的 AWS 控制面。

### 3.1 從 `deploy/aws` 歷史恢復（縮成一份新的最小範本）

新增 `deploy/aws-host/template.yaml`（取代即刪除原則下這是新檔，不是舊檔復原），只含：

- VPC、單一 public subnet、Internet Gateway、路由（沿用舊範本的 10.42.0.0/24）。
- Security Group：**無 inbound**，outbound 全開（Shioaji、FinMind、OpenAI、套件來源）。
- EC2：t4g.small、Ubuntu 24.04 LTS arm64（python3 3.12 符合 3.9–3.13 的需求）、IMDSv2 強制、EBS 加密。
- 根磁碟 gp3 40 GiB；資料磁碟 gp3 20 GiB 掛 `/srv/aiql`（換機時可保留資料）。
- Elastic IP（固定出口 IP，也是 Shioaji 台灣 IP 的來源）。
- Instance profile 只掛 `AmazonSSMManagedInstanceCore`：Owner 用 Session Manager 登入，不開 SSH port。
- DLM 每日快照，兩顆磁碟都帶 `Backup=Daily`，留 7 份（`/var/lib/aiql-host` 的 Recovery Gate 在根磁碟上，所以根磁碟也要備份）。
- user-data 只做：掛資料磁碟、建 4 GiB swap、裝 Docker Engine（含 buildx）、git、python3-venv。**不**安裝 Paper、不放秘密、不啟用任何 timer。

### 3.2 不恢復

ECR、GitHub OIDC 部署角色與 AWS 部署 workflow、SSM Document／Association（遠端命令入口）、CloudWatch Logs 上傳、SNS 告警、Secrets Manager、S3 artifact bucket、`infrastructure-change-set.py`、`codex-development-access.yaml`。這些在 10/22 已被本機版取代：映像本機建置、log 進 journald、告警寫主機 spool、秘密由 Owner 放 `/etc/aiql/secrets`。恢復它們等於同時存在兩套控制面，違反取代即刪除。

### 3.3 本機重構保留不變

`aiql-agent-paper` 全部動作、`bootstrap-host`／`install-control`／`bootstrap`、秘密規則、映像 image ID 身分、journald、告警 spool、Recovery Gate、watchdog。**Runtime、Risk、Broker、Execution 與 Paper 控制程式碼預計零修改**；實作時若發現必須改，停下回報，並依規定跑 `safety-reviewer`。Agent 仍然碰不到主機：Agent 寫出指令與預期結果，Owner 在 Session Manager 執行並貼回。

### 3.4 記憶體與映像建置

t4g.small 只有 2 GB。舊 AWS 用 GitHub Actions 建映像，現在改在主機上建，`docker buildx build` 的記憶體高峰 `UNKNOWN`。做法：user-data 先建 4 GiB swap，映像只在盤後（14:00 後、夜盤 Session 不用時）建置。若建置或日常運行出現 OOM，改為 t4g.medium（Owner 決定 D1，見 §6）。

## 4. 台灣 IP（Shioaji）

ap-east-2 是 AWS 台北區域，EIP 預期是台灣 IP，但 Shioaji 判定用的地理資料庫未查證（`UNKNOWN`）。上線第 3 步先驗證：

1. 主機上 `curl -s https://ifconfig.me` 等於 EIP。
2. 查一個公開 IP 地理服務，國別是 TW。
3. `sudo aiql-agent-paper validate-shioaji <image>` 以模擬帳戶回報可用。

任一項不通過就停下，不啟動 Paper。若 Shioaji 需要在特定時段（先前討論提到 18:00–20:00 的測試報告）以台灣 IP 操作，該步驟由 Owner 在這台主機上親自執行。

## 5. 共用研究機的規則

研究機只放研究，**沒有任何券商或 OpenAI 秘密**，也不跑 Paper。兩個專案的分隔：

| 項目 | ai-quant-lab | crypto-quant-lab |
| --- | --- | --- |
| Linux 使用者 | `aiql-research`（新建） | 維持現狀 |
| 目錄 | `/opt/ai-quant-lab-research`（0750，該使用者擁有） | `/opt/crypto-quant-lab` |
| 容器／映像名稱 | 一律 `aiql-research-` 開頭 | 維持現狀 |
| 資源上限 | 每個容器 `--memory 8g --cpus 2` | 維持現狀 |

規則：

- 不讀、不改、不停對方的目錄、容器、映像、cron、IAM、Security Group 與自動關機腳本。
- 兩邊共用同一個 Docker daemon，`docker` 群組等同 root。帳號與目錄分開只能防誤操作，不是安全隔離；因為研究機上沒有任何交易秘密，這個程度可以接受。
- 研究機是 amd64，Paper 主機是 arm64。研究映像在研究機用同一 commit 另建；凍結重跑若要和 Paper 主機比對，結果以 SHA 與數值容差核對，不假設跨架構逐位元相同。
- 研究試驗的最小紀錄依規定存在 Paper 主機 Development 環境的 append-only SQLite（`references/artifact-lifecycle.md`）。在研究機跑的結果要搬回去，這段搬運還沒有設計。

因此建議分兩段（Owner 決定 D2）：本方案只建立研究機上的帳號、目錄與上述規則文件；ai-quant-lab 真正在研究機跑研究，等下一份方案設計資料搬運與紀錄回寫，並先讀懂 crypto-quant-lab 的自動關機怎麼判斷閒置，避免研究跑到一半被關機。在那之前，研究照現行設計在 Paper 主機的 Development container 盤後執行。

## 6. 需要 Owner 決定

| # | 問題 | 建議 | 代價／差別 | 可逆性 |
| --- | --- | --- | --- | --- |
| D1 | 機型 | **t4g.small**（2 GB）＋ 4 GiB swap | t4g.medium（4 GB）每月約多 US$14，記憶體餘裕大很多 | 停機改機型即可，約 5 分鐘，盤後做 |
| D2 | 研究機這次要不要真的開始跑 ai-quant-lab 研究 | **只先建帳號、目錄、規則**，跑研究另提方案 | 現在就跑要多做資料搬運與紀錄回寫，估工多約 1.5–2 天，且自動關機機制未知 | 可逆 |
| D3 | 誰建立 AWS 資源 | **Owner 在 CloudFormation 主控台上傳範本**（Agent 給參數與核對清單） | 由 Agent 透過 AWS 連接器建立較省事，但要先確認 IAM 使用者 `ai-quant-lab-codex-development` 有建立 stack 的權限，並擴張 Agent 的 AWS 寫入權限 | 刪除 stack 即回復（保留最後快照） |
| D4 | 告警要不要推播到手機或 email | **這次不做**，維持主機 spool + journald，Owner 以 `status` 查看；另開 issue | 機器在雲上，Owner 不登入就看不到告警；加推播會重新引入 SNS 或外部通知，屬通知政策變更 | 可逆 |

Dashboard 對外公開不在範圍內；需要時用 Session Manager port forwarding 在 Owner 電腦上看。

## 7. 成本估計（每月，US$）

以 crypto 實盤機 t4g.medium 約 US$28.4 推算（同家族、同區域，small 約為一半）。ap-east-2 實際單價待 AWS 價格工具恢復後查證，以下皆為**估計**：

| 項目 | t4g.small | t4g.medium |
| --- | --- | --- |
| EC2 執行（730 小時） | ≈ 14.2 | ≈ 28.4 |
| 公用 IPv4／EIP（US$0.005／小時） | ≈ 3.7 | ≈ 3.7 |
| gp3 60 GiB（約 US$0.09–0.10／GiB） | ≈ 5.5–6 | ≈ 5.5–6 |
| 快照（增量，7 份） | ≈ 1–2 | ≈ 1–2 |
| 資料傳輸（FinMind、Shioaji、OpenAI 流量小） | < 1 | < 1 |
| **合計** | **≈ 25** | **≈ 39** |

研究機：ai-quant-lab 只在開機跑研究的時數付費，外加 `/opt/ai-quant-lab-research` 佔用的磁碟；因 D2 建議先不跑，這次增加約 0。Session Manager 不另收費。

## 8. 上線步驟

| 批次 | 誰 | 內容 | 驗證 |
| --- | --- | --- | --- |
| A0 | Owner | 核准本方案（含 D1–D4） | — |
| A1 | Agent | 新增 Decision `2026-10-27-aws-paper-host.md`；`deploy/aws-host/template.yaml`；把 `docs/operations/local-paper-host.md` 改成「Paper 主機」文件並加「AWS EC2」一節（建立、Session Manager 登入、IP 核對、swap、快照、換機）；研究機規則一節；更新 `CLAUDE.md` 第一段與相關 skill 的主機描述 | `cfn-lint`、`go test ./tests/repositoryhygiene/...`、`python -B -m unittest discover -s tests/harness`；PR CI 全綠 |
| A2 | Owner（或依 D3 由 Agent） | 在 ap-east-2 建立 stack | stack `CREATE_COMPLETE`；記下 instance ID 與 EIP |
| A3 | Owner | Session Manager 登入；核對 swap、Docker、資料磁碟掛載；§4 的 IP 檢查 1、2 | 貼回輸出 |
| A4 | Owner | 在主機 clone `main` 的精確 commit，依主機文件「從零安裝」第 1–8 步：建映像、建控制包、`bootstrap-host`、`install-control`、放秘密、`refresh-secrets`、`bootstrap`（第一份 Context 由 Agent 起草、Owner 核准後 commit） | `status` 符合文件第 8 步；`validate-shioaji` 可用 |
| A5 | Owner | `prepare-daily` → `migrate-daily <id>/paused-validation-YYYY-MM-DD`（08:15 前或 14:00 後）→ 確認後一般切換 | `portfolio_paper_configured`；`runtime_started`、`full_cycle_completed` 為 `not_observed` |
| A6 | Agent | 更新 `workspace/releases/paper-current.yaml`（schema 2）並 commit | — |
| A7 | Owner | 研究機：建 `aiql-research` 使用者與目錄（Agent 給精確指令） | `id aiql-research`、目錄權限 |

估工：Agent 有效開發約 0.5–1 天（A1、A6、Context 草稿與指令清單）。Owner 主機操作約 2–3 小時，分在一到兩個盤後時段。第一個完整交易日的觀察另計，不算工程時間。

## 9. Rollback

- A2 之後任何一步失敗：Paper 本來就是停止狀態，維持不啟動即可。刪除 stack（先手動建一份最後快照），帳單隨即停止。
- Paper 已啟動後要撤回：`sudo aiql-agent-paper safe-close`，確認零部位與對帳後再刪 stack。
- 本方案不碰 crypto-quant-lab 的實盤機、EIP、Bitget 白名單、Cloudflare 與研究機既有設定，所以 rollback 不影響加密貨幣專案。

## 10. 明確不包含

Live 的任何工作；Risk 上限、策略名單或 Investment Mandate 的變更；告警推播；Dashboard 對外公開；Agent 直接操作主機的權限；ai-quant-lab 在研究機上實際跑研究（D2 的建議）；crypto-quant-lab 任何資源的變更。
