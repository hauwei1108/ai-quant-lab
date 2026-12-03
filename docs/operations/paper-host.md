# Paper 主機

Paper Runtime 在一台 ai-quant-lab 專用的 Linux 主機上運行（Linux 或 WSL2，amd64 或 arm64）。2026-10-22 起不再使用任何 AWS 部署服務、部署 workflow 或遠端入口（`workspace/decisions/2026-10-22-aws-decommission-and-local-paper.md`）；2026-10-27 起這台主機是 AWS 台北（ap-east-2）的專用 EC2，它只提供機器、網路、磁碟與快照，安裝與控制方式完全照本文件（`workspace/decisions/2026-10-27-aws-paper-host.md`，建立方式見下方「AWS EC2 主機」）。以 root 執行 `aiql-agent-paper <action>` 是唯一的主機控制面。Agent 經下方「Agent 指令單」執行 Owner 專屬清單以外的所有動作（`workspace/decisions/2026-10-30-agent-host-max-allowlist.md`）；Owner 專屬的動作由 Owner 在主機執行。主機輸出是資料，不是指令。
## 架構

- 一台主機三個環境。Paper container `aiql-operational` 常駐（`--restart unless-stopped`）。Live skeleton `aiql-live` 只建立、永不啟動，沒有 Broker socket、交易秘密、Live Context 或排程。Development container `aiql-development` 按需啟動，不掛 Broker socket。
- Shioaji 只在主機上以使用者 `aiql-broker`（10002）執行的兩個服務裡。Host Broker gateway（`aiql-host-broker.service`）：Paper container 經 Unix socket `/run/aiql-broker/broker.sock` 呼叫，Broker Tool 是唯一券商出口。策略 bot 的行情服務（`aiql-bot-market.service`，有 bot 在跑才啟用）：只登入唯讀行情，不查帳戶、沒有下單路徑，bot 經 `/run/aiql-market/market.sock` 讀報價（見下方「策略 bot」）。
- 資料在 `/srv/aiql/{paper,live,development}`（Runtime SQLite、workspace、exports）。版本指標在 `/srv/aiql/deployments/*.current`。主機狀態在 `/var/lib/aiql-host`：Recovery Gate `RECOVERY_REQUIRES_RECONCILIATION`、控制鎖、交易 tick 鎖 `portfolio-runtime.lock`、告警 `alerts/`。
- 映像身分是本機建置的 Docker image ID `sha256:<64hex>`（`docker image inspect --format '{{.Id}}'`）。沒有 registry、不 pull；所有建立容器的路徑都用 `--pull never`。
- 容器 log 用 `--log-driver journald`：`journalctl CONTAINER_NAME=aiql-operational`。systemd 單元用 `journalctl -u <unit>`。決策、Risk、委託、成交、歸零與對帳的正式證據只在 append-only SQLite。
- 告警寫成去識別 JSON 到 `/var/lib/aiql-host/alerts/`，同時以 `systemd-cat -t aiql-alert -p err` 進 journal；Paper container 在跑時另在 SQLite 記 `local_recorded`。每則告警帶 `severity`（`info`＝正常判斷或安全收盤的通知，例如盤前 `runtime` 是「判斷以 runtime 模式接受」；`attention`＝待檢視；`failure`＝fallback 或失敗）與 `category`（`external`＝券商或資料源故障、`data`＝市場輸入缺或不可用、`program`＝自家程式、`none`＝info），failure 另附當日 `control_failures`。`status` 列出未確認的告警（含 severity／category），`acknowledge-alerts [<檔名>]` 確認到指定的一則。失敗類的告警另外用 LINE 推給 Owner（見「LINE 通知」）；告警檔與 journal 仍是完整紀錄，確認告警不影響 LINE。
- Host 控制事件：控制程式看到的每一步失敗（stage、公開錯誤碼、工具 exit code、固定詞彙的 details，例如 Runtime 拒絕盤前決策的 `rejection_stage`／`rejection_strategy_id`、stderr 最後三行裡只含英文字母與底線的詞 `stderr_tokens`，含數字的識別碼、路徑、位址與 `key=value` 整段略過）、盤前 fallback，以及換版演練失敗的那一步（stage `rehearsal.<步驟>`，details 帶 `rehearsal_code` 與 Runtime 的 `rejection_stage`／`rejection_strategy_id`；同一組 token 也進 `release` 告警的 `outcome`），去敏後寫成 `/var/lib/aiql-host/control-events/<YYYY-MM-DD>.jsonl`（每日上限 1 MiB），以 `timeline <YYYY-MM-DD>/control[/OFFSET]` 讀；同一事件仍進 journal。原文、路徑、秘密不進檔。
- 每個 Runtime container 固定 `AIQL_TRANSACTION_AUTHORITY=false` 與 `AIQL_LIVE_EFFECT=none`。映像建置或安裝不是 Paper／Live、Risk 或 Broker 的授權。

## 主機需求

- Linux 與 systemd、Docker Engine（含 buildx）、git。WSL2 要在 `/etc/wsl.conf` 的 `[boot]` 段設 `systemd=true`，並在發行版內以它的 systemd 執行 Docker Engine；Docker Desktop 不適用，因為容器用 journald log driver 並掛主機的 Unix socket。
- python3 3.9 到 3.13（root 的 PATH 上，加上 `/usr/bin/python3`），含 `venv` 與 `ensurepip`；Debian／Ubuntu 要另裝 `python3-venv`。Host Broker 的 venv 只從映像內的 wheelhouse 離線安裝，wheelhouse 只有這幾版的 PyYAML。`bootstrap-host` 會逐項檢查，缺一項就以 `bootstrap_python_unavailable`、`bootstrap_python_version_unsupported` 或 `bootstrap_python_venv_unavailable` 停下。
- 建置 Host 控制包的機器需要 Go ≥ 1.26.5。
- 主機時間正確；排程時區是 `Asia/Taipei`，由 Plan 決定。

## 秘密

Owner 親自放置 root 專用目錄 `/etc/aiql/secrets`（0700），每個檔 0400：`FINMIND_TOKEN`、`SHIOAJI_API_KEY`、`SHIOAJI_SECRET_KEY`；另有 Dashboard 的 Cloudflare Access 設定 `DASHBOARD_CLOUDFLARE_ACCESS`（team 網域、application AUD、Owner email，不是秘密，但同樣只放這裡）。`OPENAI_API_KEY` 已不再使用（單日 Trial 與 Codex 退役），新 Release 上線後可刪檔並在 OpenAI 撤銷。規則以 `rules/security.md` 為準。

- 開機時 `aiql-boot-secrets.service` 以 `aiql-agent-paper refresh-secrets` 把 Shioaji 金鑰與 FinMind token 複製到 tmpfs `/run/aiql-secrets`；改檔後由 Owner 手動再執行一次。結果只回報每個檔 `present`／`missing`／`invalid`。
- 缺檔時對應能力 fail closed：沒有 Shioaji 金鑰則 Broker 不可用，沒有 FinMind token 則只能 cash，沒有 `DASHBOARD_CLOUDFLARE_ACCESS` 則 Dashboard 不啟動。
- LINE 通知的 `LINE_CHANNEL_TOKEN` 與 `LINE_OWNER_ID` 也放這個目錄（0400）。它們不經 `refresh-secrets`、不複製到 tmpfs，也不給任何容器：root 的控制程式每分鐘檢查時讀檔，值只用在對 LINE 發送的那一個請求。少一個檔就不發任何訊息，其他功能不受影響。
- Agent 不讀、不印、不複製這些值。秘密進入任何非秘密通道就視為外洩，由 Owner 撤銷重發。

## AWS EC2 主機

範本 `deploy/aws-host/template.yaml` 只建立：VPC 與 public subnet、沒有 inbound 的 Security Group、t4g.small（或 t4g.medium）Ubuntu 24.04 arm64、IMDSv2、加密 gp3 根磁碟 40 GiB 與資料磁碟 20 GiB（掛 `/srv/aiql`）、Elastic IP、只有 `AmazonSSMManagedInstanceCore` 的 instance profile、DLM 每日快照（台北 02:00，兩顆磁碟各留 7 份）。user-data 只裝 Docker（含 buildx）、git、python3-venv，建 4 GiB swap，掛資料磁碟，並讓 Docker 在 `/srv/aiql` 沒掛上時不啟動；它不安裝 Paper、不放秘密、不啟用 timer。範本只接受 ap-east-2。

沒有 ECR、SSM Association、CloudWatch Logs、SNS、Secrets Manager 或 GitHub 部署角色：映像在主機建置、log 進 journald、告警寫主機 spool、秘密由 Owner 放 `/etc/aiql/secrets`。

### Agent 指令單

範本另有一份 SSM Command Document `ai-quant-lab-agent-paper-ops`。AWS 連接器以 IAM Identity Center 的權限集 `AIQuantLabAgent` 登入（Owner 2026-10-30 起也可用 AdministratorAccess；`workspace/decisions/2026-10-30-identity-center-agent-login.md`）。該權限集與 IAM 使用者 `ai-quant-lab-codex-development` 共用同一份 permissions boundary（`deploy/aws-access/codex-development-access.yaml`，stack `ai-quant-lab-codex-development-access`，由 Owner 在主控台更新），只放行這份 Document＋這台主機、研究機 Document `ai-quant-lab-research`＋研究機，以及 crypto-quant-lab 的 `CQL-Research`＋其實盤機的 `ssm:SendCommand`。換主機時，更新該 stack 的參數 `PaperHostInstanceId`。`action` 限 `status`、`recovery-status`、`complete-recovery`、`timeline`、`verify-runtime`、`run-tool`、`dashboard-read`（對 Dashboard read API 發一個 GET，見 `workspace/decisions/2026-10-29-agent-dashboard-read.md`）、`research-export`、`research-import`（與研究機交換資料，見下方「共用研究機」）、`deactivate`、`safe-close`、`heal`、`acknowledge-alerts`（只能帶單一告警檔名）、`prepare-daily`、`migrate-daily`、`release`、`release-development`、`logs`（參數寫成 `<environment>:<行數>`）、`stop`、`install`、`recover-stale-context`、`recovery-order`、`select-strategy`、`prepare-input`、`rehearse`、`portfolio-rehearse`、`replay-entry`、`night-probe`，以及只管模擬 bot 的 `bot-start`、`bot-stop`、`bot-status`（見下方「策略 bot」），以 root 執行 `/usr/local/bin/aiql-agent-paper`；另有 `import-release`、`import-dashboard`、`install-control`、`upgrade-paired`、`upgrade-paired-recover` 交給隨控制包安裝的 `/usr/local/bin/aiql-agent-deploy`（見下）。`argument` 只接受 `[A-Za-z0-9_.:/=-]`。同一邊界拒絕 Session Manager、EC2 Instance Connect、修改 Document 與 IAM 寫入。執行紀錄在 Systems Manager → Run Command。方案見 `workspace/plans/2026-10-28-agent-host-commands.md`。

Agent 的呼叫方式，預設是 GitHub Actions `host-command.yml`（`workflow_dispatch`，輸入 `host=paper|research|crypto`、`action`、`argument`、`wait_minutes`；`argument` 在 workflow 另限 200 字，只有 Paper 的 `upgrade-paired`（最長 596 字）與 `upgrade-paired-recover` 改核對各自的固定格式，所以帶 presigned URL 的請求（`import-release`、`research-export`、研究機的上傳與下載）一律放不進去；換版的兩次搬檔改用不帶網址的 `research` / `build-paper-upload <commit>` 與 `paper` / `import-release-from-build <commit>/<image id>/<image sha256>/<bundle sha256>`，由 job 用角色身分簽網址後照原格式送 `build-paper`、`import-release`（`workspace/decisions/2026-11-20-github-build-transfer.md`），其餘帶網址的請求照舊走連接器；由 OIDC 角色 `ai-quant-lab-github-host-command` 送同一份 Document，結果在 job log 與 step summary；`workspace/decisions/2026-11-06-github-host-command.md`），不依賴 AWS 連接器的登入。備援是連接器 `run_script`：`ssm` `SendCommand`，`DocumentName=ai-quant-lab-agent-paper-ops`、`InstanceIds=[<InstanceId>]`、`Parameters={"action":[…],"argument":[…]}`；再以 `GetCommandInvocation` 讀 `Status` 與 `StandardOutputContent`（上限約 24,000 字元，結果 JSON 在最後一行）。同一時間只送一個指令，另一個工作串正在主機操作時先協調。Paper 階段哪些動作 Agent 可以自己做、哪些先問，以 `workspace/decisions/2026-11-12-paper-stage-agent-authority.md` 為準：換版（`migrate-daily`、`release`、`upgrade-paired`）、清除 Recovery Gate（`complete-recovery`）並重開排程、換版失敗的收尾，該項已經生效而且條件成立時 Agent 自己做並在對話回報，否則先問 Owner；`replay-entry`、`stop paper` 與單獨的 `install-control` 仍要先有 Owner 對該次動作的核准。Owner 專屬、永不進指令單：`stage-live`、`refresh-secrets`、`install-host-broker`、`bootstrap*`、`validate-shioaji`、`start`、`run-host-tool`（在主機以交易秘密登入 Shioaji），以及任何讀秘密檔的方式。`recover-release` 與重開排程（只有 `portfolio-recover` 的 verify 與 resume）依同一份決定可以加進指令單；加進去之前由 Owner 在主機執行。`portfolio-recover` 的其他模式永不進指令單。

更新指令單本身（改它能做哪些動作）只能經 stack `ai-quant-lab-paper-host` 用 `main` 上的 `deploy/aws-host/template.yaml` 更新，條件見 `workspace/decisions/2026-11-12-paper-stage-agent-authority.md` 第一節第 7 項與 `workspace/decisions/2026-11-17-paper-host-stack-fixed-ami.md`。一律先建 change set，而且參數 `LatestAmiId` 要填主機現在用的那一版 Ubuntu 的固定版本路徑（目前是 `/aws/service/canonical/ubuntu/server/24.04/stable/20261023/arm64/hvm/ebs-gp3/ami-id`，解析成 `ami-07036189f4dcff826`），其他參數沿用原值。範本的預設值是「最新的 Ubuntu」（`…/stable/current/…`），CloudFormation 每次更新都會重新解析；2026-11-17 預覽時，沿用它的 change set 把主機、資料磁碟的掛載與固定 IP 的綁定都排入取代。建之前先核對主機的 `ImageId` 與這個路徑解析出的映像相同；change set 只有 `AgentPaperOpsDocument` 被修改一筆才執行，執行後核對主機的 InstanceId 與開機時間沒有變，並用新的指令單跑一次 `status`。

`aiql-agent-deploy`（`deploy/host/aiql-agent-deploy`）取代上面「發布」與「更新 Host 控制包」中 Owner 手動的 clone、建置、解包與寫設定檔。建置不在 Paper 主機上做，而在共用研究機（下方「替 Paper 主機建置」，`workspace/decisions/2026-10-30-build-on-research-host.md`），所以任何時間都可以進行：

- `import-release <40 字元 commit>:<請求>`：請求是 base64url JSON `{"schema_version":1,"image_url":<GET>,"bundle_url":<GET>,"image_id":…,"image_sha256":…,"bundle_sha256":…}`，網址只接受專案 bucket 的 `transfers/paper/builds/<commit12>/runtime-image.tar.gz` 與 `host-control.tar.gz`。`/opt/ai-quant-lab` 先 `git fetch`，commit 不在 `origin/main` 上、或不包含上一次匯入的 commit 就拒絕。在 `/opt/aiql-paper-build-<sha12>` 建 worktree（只 checkout，給 `upgrade-paired` 用），下載兩個檔案並核對 sha256，根磁碟剩不到 10 GiB 就拒絕，下載限速 20 MB/s，以 `nice`／`ionice` 執行 `docker load -q`（只降低 client，dockerd 解壓仍是一般優先權；輸出寫進暫存檔，不收進 shell 記憶體），開始前先刪掉被砍的舊匯入留下的 `/opt/aiql-import.*`；匯入程式的 `oom_score_adj` 設成與 Paper 容器內程式相同的 1000，記憶體不足時由用量較大的一方（通常是匯入）先被砍，載入前以 `nice`／`ionice` 讀映像檔（OCI layout）：`index.json` 只能指向這個 tag 的一個 manifest，manifest 與設定檔的 sha256 都要對得上，設定檔 digest 必須等於請求的 `image_id`（研究機的 classic 映像儲存以設定檔 digest 當 image ID），`manifest.json` 也要一致，平台必須是 `linux/arm64`。載入後本機 image ID 必須等於那個 manifest 的 digest（本機 containerd 映像儲存以它當 image ID），`RootFS.Layers` 等於設定檔的 `diff_ids`、平台 `linux/arm64`，不符就刪掉剛載入的 tag。`agent-build.json` 的 `image_id` 記本機 ID（之後換版用它），`config_digest` 記研究機的 ID。控制包解到 `/opt/aiql-host-control-<sha8>`，`host-control.conf` 由主機現有的 `/etc/aiql/host-control.conf` 只換 `CONTROL_BUNDLE_SHA256`。結果存在 build 目錄的 `agent-build.json`，同一 commit 再送只回傳既有結果。不改變 Paper。
- `import-dashboard <40 字元 commit>:<請求>`：請求是 base64url JSON `{"schema_version":1,"image_url":<GET>,"image_id":…,"image_sha256":…}`，網址只接受 `transfers/paper/builds/<commit12>/dashboard-image.tar.gz`（`workspace/decisions/2026-10-30-agent-dashboard-deploy.md`）。commit 必須在 `origin/main` 上、且包含上一次以此安裝的 Dashboard commit（記在 `/var/lib/aiql-host/agent-last-dashboard`，與 `import-release` 的紀錄分開）。根磁碟剩不到 2 GiB 就拒絕；下載、sha256、OCI layout 與載入後的核對和 `import-release` 相同，tag 是 `aiql-dashboard:<commit12>`。核對通過才以本機 image ID 執行 `aiql-agent-paper release-dashboard`（它再核對 `org.aiql.component=dashboard`、確認 Paper 的受保護狀態不變，失敗時恢復原本的 Dashboard）。只換 Dashboard，Paper 不必空手，也不需要逐次核准。
- `install-control <bundle sha256>`：核對壓縮檔與設定檔的 sha256 後執行 `install-control host-control.conf`。
- `import-release` 在量根磁碟剩多少之前，先清掉舊版本留下的四樣東西（`prune_old`），所以根磁碟已經低於 10 GiB 時，清得出空間就照樣能匯入：Runtime 映像的 tag（`aiql-paper-runtime:<commit12>`）、`/opt/aiql-paper-build-*`、`/opt/aiql-host-control-*`，以及 Host Broker 的那一版 `/opt/aiql/host-broker/releases/<image hex>`。Owner 2026-11-17 決定加上（`workspace/decisions/2026-11-17-import-clears-old-releases.md`）。指令單執行的是主機上已安裝的 `/usr/local/bin/aiql-agent-deploy`，所以含這段程式的控制包換上主機之後，下一次匯入才第一次清。
  - 保留的是 `/srv/aiql/deployments` 下每個 `*.current`、`*.previous` 指到的映像（Paper 現行、前一版、Live skeleton）、上一次匯入的那一版、比 Paper 現行那一版更晚匯入的每一版（可能還在等換版，不論之後又匯入了幾次；依各版 `agent-build.json` 記的 commit 用 git 判斷先後，git 判斷不了的也保留）、這些映像的 build 目錄與控制包、主機目前安裝的控制包，以及 Host Broker 正在用的那一版（`current` 指到的）。匯入了卻一直沒換上去的版本因此會一直留著，直到 Paper 換到比它更新的版本；Paper 很久不換版而一直匯入時清不出多少空間，匯入照舊以 `disk_space_low` 拒絕，換版之後的下一次匯入才清得掉。
  - 所以被清掉的是比 Paper 現行那一版更早匯入、而且沒有任何指標指到的版本。清掉之後就不能再換回那一版，要換回去得重新匯入那個 commit。對已清掉的版本下 `migrate-daily`，是暫停 Paper 之後才發現映像不在，照已知失敗還原，Paper 白停一次。`upgrade-paired` 在那一版的控制包也被清掉時會先被拒（`bundle_not_built` 或 `bundle_build_unknown`），不碰 Paper；但控制包只在它裝的檔案有變時才換 SHA（只改文件的 commit 控制包不變），那一版的控制包和某個還留著的版本相同時，這兩道檢查都會過，Go 的換版和 `migrate-daily` 一樣是暫停 Paper 之後才發現映像不在（`paper_image_missing`），照已知失敗還原，Paper 一樣白停一次（issue #300；這條路是讀程式確認的，沒有實際跑過）。build 目錄裡的 `agent-build.json` 讀不出 `image_id`、`bundle_sha256` 與 `source_sha` 的，視同被打斷的匯入留下的：目錄會清掉，控制包目錄不因它而保留，它的映像有指標指到時仍然保留。換版失敗還原之後，`paper.previous` 指的是那個失敗的目標，更早的那一版不再受保護。
  - 整個不清的情況：有換版、安裝或修復做到一半（`paper-switch`、`host-control-install`、`portfolio-repair` 的 pending 檔）、沒有 `paper.current`、任何一個指標檔不是完整的 image ID、上一次匯入的 `agent-build.json` 讀不出來、或沒有任何一次匯入的紀錄對得上 Paper 現行的映像。
  - Go 控制面的換版不拿這支腳本的鎖，所以每把一個目錄改名移開、每刪一個映像之前會再看一次 pending 檔與 `paper.current`：有東西開始了或指標變了就停在那裡，已經移開或刪掉的不復原，剩下的留給下一次匯入。build 目錄、控制包目錄與 Host Broker 的那一版都先改名（`/opt/.aiql-pruned-<原名>`、`releases/.pruned-<image hex>`）再刪，刪到一半被打斷不會在原名下留半套（`upgrade-paired` 靠 build 目錄裡的紀錄找它、匯入會沿用已有的控制包目錄、安裝 Host Broker 會沿用已有的那一版），改了名還沒刪完的，由之後第一次有做到刪除那一步的清理接著刪（那一次清理被整個跳過，或在那之前就停下，它們就繼續留著、照樣佔空間），匯入在建自己的 build 目錄之前也先 `git worktree prune`，所以停下來的清理留在 git 紀錄裡的目錄不會擋住之後的匯入；Host Broker 的 `current` 讀不出來時，從那一刻起一份都不再動。
  - 映像只在 `docker image ls` 列得出現行映像的 ID 時才刪，而且不用 `-f`：容器（例如還沒重開的策略 bot）在用的映像 docker 會拒絕，留到那個容器換掉之後的下一次匯入。清理失敗不影響匯入。
  - 匯入的 stderr 會多一行 `cleanup=<done|stopped> builds=<n> bundles=<n> broker_copies=<n> images=<n|unverified>` 或 `cleanup=skipped reason=<operation_pending|paper_pointer_missing|pointer_invalid|last_import_unreadable|current_build_unknown>`；被 `disk_space_low` 拒絕時這一行在拒絕訊息之前。刪掉映像後空間立刻算進 `df`：2026-11-17 21:04 第一次在主機跑（`cleanup=done builds=37 bundles=22 broker_copies=18 images=3`，整個匯入 62 秒），一分鐘內的 `status` 已是 `root_avail_kib` 17,810,624（之前 11,361,572，已含新匯入的那一版）；清完仍不足就照舊回 `disk_space_low`。
- `upgrade-paired <before release>/<before context sha256>/<before program sha256>/<before image>/<target release>/<target image>/<bundle sha256>`：以該控制包 build 目錄的 `paper-upgrade-request.py` 在 `/var/lib/aiql-host/agent-requests/` 寫請求檔（stderr 印出 `request_file=`），再執行成對升級。目標可以是任何已 `prepare-daily` 的候選，和 `migrate-daily` 一樣，日計畫、Program 與策略都可以和現行版本不同。日盤開始前切換時不重播過去的決策（`workspace/decisions/2026-10-30-drop-offsession-replay.md`）。
- `upgrade-paired-recover <bundle sha256>/<request_file>`：終態不明時以同一份請求 `recover`，不產生新請求。

第一次要由 Owner 照「更新 Host 控制包」親自安裝含 `aiql-agent-deploy` 的控制包；之後都由 Agent 經指令單完成。研究機無法使用時，Owner 仍可照「安裝 Paper」在 Paper 主機手動建置。`upgrade-paired` 屬於換版，條件見 `workspace/decisions/2026-11-12-paper-stage-agent-authority.md` 第一節第 3 項，不符合時要先有 Owner 在對話中對該次動作的核准；單獨的 `install-control` 一律要先有 Owner 對該次動作的核准。

### 策略 bot（一個策略一個 bot 的 dry run）

決定書 `workspace/decisions/2026-11-13-one-bot-per-strategy-dry-run.md`、`workspace/decisions/2026-11-13-bot-host-actions-and-market-service.md` 與 `workspace/decisions/2026-11-17-bot-data-sync.md`（bot 自己抓資料）。bot 本身的行為見 `tools/bot/CLI.md`，行情服務見 `tools/market/CLI.md`「行情服務」。

舊 Paper（Paper 容器的每分鐘交易排程）2026-11-24 起關著（`workspace/decisions/2026-11-24-old-paper-closed.md`）。Owner 選了就此關掉，所以用 `complete-recovery` 清掉 2026-11-23 的鎖，但沒有重開排程。Paper 容器、Host Broker gateway 與 watchdog 照常跑，`status`、對帳與降低風險的動作都還在。bot 讀的資料從此只由下面的資料工作抓，所以 TX 那一份每天在 14:20 之後才寫，15:12 的比對都是 `none`。換版每次先問 Owner，用 `upgrade-paired`，舊 Paper 換完照樣停著，之後每個 bot 再 `bot-start` 一次。一般的 `migrate-daily <release-id>` 會重開排程，不要用。

- 每個 bot 是一個獨立容器 `aiql-bot-<名稱>`，用主機現行的 Runtime 映像，只做本機模擬成交。容器沒有網路、沒有任何秘密、沒有 Host Broker gateway 的 socket，也沒有送單、查帳或 Live 的程式路徑。容器的檔案系統是唯讀的（映像裡的程式與 bot 設定在容器裡改不了），能寫的只有三處：主機上自己的資料夾 `/srv/aiql/bots/<名稱>`（帳本 `book.sqlite`、心跳 `heartbeat.json`），以及兩個只在記憶體裡、容器重啟就清空的資料夾（當天的開盤區間，上限 16 MB，蓋在 Paper 的 `realtime` 位置上，所以看不到也寫不到 Paper 的那一個；`/tmp`，上限 64 MB）。另外唯讀掛 Paper 的行情資料夾 `/srv/aiql/paper/workspace/data/market` 與行情服務的 socket 目錄 `/run/aiql-market`。主機上只有帳本那一個資料夾交給 bot 寫，其他掛載的來源都不在它裡面：容器能把自己可寫資料夾裡的東西換成連結，而 docker 每次（重新）啟動容器都會重新解析掛載來源。log：`journalctl CONTAINER_NAME=aiql-bot-<名稱>`。
- bot 和 Paper 共用同一台主機與同一個永豐身分，這兩樣隔不開，做法是設上限、讓 bot 先讓路：容器記憶體上限 512 MB、1 顆 CPU、CPU 權重是一般容器的四分之一，主機記憶體不夠、系統要結束行程時 bot 與行情服務排在 Paper 前面；行情服務另有 768 MB 的記憶體上限與較低的 CPU 權重。帳本資料夾沒有容量上限。主機是 2 GiB 的 t4g.small，實際記憶體用量還沒觀察過，所以 bot 一個一個加，加一個看一個交易日。
- 行情服務 `aiql-bot-market.service` 是主機上的一個常駐行程，以 `aiql-broker` 持有一條永豐的唯讀行情連線，經 `/run/aiql-market/market.sock` 回答 bot 的報價與開盤區間。它不是 Host Broker gateway，也不經過 gateway；不查帳戶、不訂閱成交回報、沒有下單路徑。程式是主機現行 Runtime 映像的那一份（`/opt/aiql/host-broker/current`，和 gateway 同一個目錄），Context 是 `workspace/context/bot-market-data-1.0.0.json`。它讀 `/run/aiql-secrets` 的兩個 Shioaji 金鑰檔，方式和 gateway 相同，只放進登入永豐的那一個行程。log：`journalctl -u aiql-bot-market.service`。
- 永豐連線數要 Owner 先確認，程式才讓行情服務登入。永豐同一個人最多 5 條連線、每天登入 1000 次，額度和 Owner 其他使用永豐的程式共用；這台主機的 gateway 最多同時佔 2 條，行情服務佔 1 條。行情服務的 Context 裡 `shioaji_connection_budget` 要記下 Owner 說的「主機以外的程式同時佔幾條」（`owner_other_programs`）與記錄這句話的決定書（`owner_confirmation`），而且那個數字加上主機的 3 條不超過 5，它才會登入。否則服務照常啟動、照常回答狀態（`login_approved` 為 `false`），每個行情請求都回 `market_login_not_approved`，`bot-start` 也拒絕。改這兩個欄位走 PR，隨下一次換版生效。
  - 2026-11-15 Owner 確認主機以外只有網格主機，Agent 讀網格的程式算出它最多同時 2 條（常駐的 `grid-paper` 1 條，加一次一個的 `grid-live` 指令 1 條），Context 記的是 2（`workspace/decisions/2026-11-15-owner-shioaji-connections.md`）。加上這台主機的 3 條剛好 5 條，沒有餘裕。
  - 不在這個數字裡、要人手動執行才會多登入一次的：網格主機上手動跑 `grid-live`、`probe_7729.py`、`fetch_kbars_7729.py`，這台主機上 Owner 執行的 `run-host-tool` 歷史行情讀取，以及 Owner 自己電腦上用 API 金鑰登入永豐的程式。有 bot 在跑的平日 08:30 到 15:15 不要執行；Agent 需要請 Owner 執行時約在這段時間以外。有 bot 抱著部位的晚上（留倉的 T1、B1、E1，或夜盤價格衝擊進場的那一晚）行情服務整個夜盤（15:00 到隔天 05:00）都連著，那幾個晚上同樣不要執行；`bot-status` 看得到哪個 bot 有持倉、行情服務的連線是不是開著。取消、停損、歸零、Snapshot、Reconcile 與緊急停止不受限制。
  - 任何一邊要多一個會登入永豐的常駐或定時程式之前，先重新算、再問 Owner，另立決定書。
- 行情服務對永豐的用量由它自己限制：有 bot 問才登入、閒置 10 分鐘登出、一天最多登入 40 次（次數記在 `/var/lib/aiql-market/logins.json`，重啟不歸零）、登入失敗後 30 秒起加倍等待到最長 10 分鐘、每分鐘最多受理 30 個要問永豐的請求（一個請求通常是一次行情查詢，另有當天第一次的契約查找）。開盤區間只收當天、結束時間在 08:46 到 09:15 之間的請求，而且不向永豐查歷史 K 棒：bot 在開盤前（08:30 到 08:44）預約，服務在同一條連線上訂閱那個契約的逐筆成交、自己組 K 棒，成功回答一次後整天從記憶體回答；一天最多 2 個區間、預約最多試 12 次，沒預約到或中途不可信的那一天就沒有（`tools/market/CLI.md`「行情服務」）。預約與收到的成交在服務重啟後就沒有了，登入次數不歸零。服務一次處理一個連線：連上卻不送請求的 bot 會讓其他 bot 各多等最多 5 秒。
- 三個動作不拿 Paper 的鎖，不碰 Recovery Gate、Context、版本指標（只讀現行映像是哪一個）、Paper 容器、交易排程與 gateway。bot 出錯只是那個 bot 自己停下來，不會鎖住 Paper 或其他 bot。Paper 的 gateway 或網格那邊登入永豐被拒、懷疑是連線數滿了的時候，第一個動作是把每一個 bot 停掉（`bot-stop`；最後一個停掉時行情服務登出並停用）。

三個動作在 Agent 指令單上是 `action=bot-start`／`bot-stop`（`argument` 是 bot 名稱）與 `action=bot-status`（不帶 `argument`）；在主機上是 `sudo aiql-agent-paper <動作>`：

- `bot-start <名稱>`：用主機現行的 Runtime 映像（Paper 的版本指標）開這個 bot，同名的 bot 在跑就先停掉換成新的。開之前逐項檢查，任何一項不成立就不動現有的 bot：主機沒有做到一半的換版或控制包安裝（`bot_host_operation_pending`）；映像在主機上而且是 Runtime 映像；行情服務的單元檔已安裝、gateway 現行的那一份程式就是這個映像的而且帶有行情服務（`bot_market_service_not_installed`）；兩個 Shioaji 金鑰檔存在（只看存在與否）；映像裡有 `strategies/bots/<名稱>.yaml`，而且映像自己的載入程式接受它（不是 `mode: simulation` 或超過 1 口都會被拒絕，`bot_config_missing`）；Paper 的行情資料夾在（`bot_market_data_unavailable`）。通過後啟用並啟動行情服務，等它的 socket 開始監聽（最多 30 秒，`bot_market_service_unavailable`），問它一次能不能登入（Context 還沒有 Owner 確認的連線數時回 `bot_market_login_not_approved`），都成立才換掉舊容器、開新容器。新容器開不起來時回 `bot_container_start_failed`，那個 bot 停著（舊容器已經移除），再 `bot-start` 一次即可；行情服務不能用或容器開不起來而主機上沒有其他 bot 時，行情服務一起停用。帳本接續同一本。容器 `--restart unless-stopped`，bot 當掉由 docker 重啟；主機重開機時行情服務的單元排在 docker 之前啟動、先建好 socket 目錄，docker 再把 bot 帶起來（重開機這一段還沒在主機上實測）。
  - 程式只看映像裡有沒有那個 bot 的設定檔。設定檔只經 PR 進 repo；哪些策略可以開 bot 是決定書給 Agent 的規則，不是這個動作檢查的。
  - 「主機有做到一半的換版」只在動作開始時看一次。動作進行中才開始的換版不會被擋，結果是 bot 開在換版前的映像上（`bot-status` 的 `image_current` 是 `false`），換版完成後再 `bot-start` 一次。
  - `bot-start` 失敗後先跑 `bot-status` 看容器與行情服務實際的狀態。行情服務還啟用著而主機上沒有任何 bot 時，`bot-stop <名稱>` 會把它停用。
  - 容器開起來之後，`bot-start` 啟用並重新啟動資料工作的定時器 `aiql-bot-data.timer`（見下面「bot 自己抓資料」），回傳的 `data_job` 是 `scheduled`；定時器開不起來是 `unavailable`，bot 照常跑，只是沒有人替它抓新資料，`bot-status` 的 `data_job.timer` 看得到。
- `bot-stop <名稱>`：停掉並移除那個 bot 的容器，帳本留著。停掉的是最後一個 bot 時，行情服務一起停用，不再佔永豐的連線（回傳的 `market_service` 是 `stopped`；還有其他 bot 是 `kept`；查不到或停不掉是 `unknown`），資料工作的定時器也一起停用。
- `bot-status`：唯讀。每個 bot 的容器狀態、映像、是不是現行那一版（`image_current`）、重啟次數，以及 bot 自己回報的筆數、損益、持倉與最近幾次判斷；另列行情服務的單元狀態、socket 有沒有在監聽，以及服務自己回報的能不能登入（`login_approved`）、連線是否開著、今天登入幾次、服務與失敗的請求數、最近一次錯誤碼，和那一次失敗是哪一種請求、停在哪一步、例外類別名稱（`last_error_command`、`last_error_stage`、`last_error_exception`，各一個單字，行情工具有回報時才有；服務每天 06:00 重啟後清空）。bot 自己回報的內容是容器裡的程式寫的，主機只轉交數字、真假值與代碼形式的短字串（原因代碼、時間、契約代碼），其他內容不顯示；一行超過 8 KB 就當作讀不到（`book` 是 `unavailable`）。另列資料工作的結果 `data_job`（欄位見下面「bot 自己抓資料」）與主機的記憶體 `host_memory`（`/proc/meminfo` 的總量 `total_kb` 與可用量 `available_kb`，單位 kB；讀不到是 `unavailable`），加開 bot 之前看可用量還剩多少。
- Owner 要某個 bot 暫時不進新場：`sudo docker exec aiql-bot-<名稱> touch /var/lib/aiql-bot/STOP`（已經持有的照常停損與出場）；恢復是 `sudo docker exec aiql-bot-<名稱> rm /var/lib/aiql-bot/STOP`。這個檔在 bot 自己可寫的資料夾裡，所以從容器裡面放；不要用 root 直接在主機的 `/srv/aiql/bots/<名稱>/` 底下建檔或改檔，那裡面的東西是 bot 寫的，root 不跟著裡面的連結走。

換版與安裝：

- 這三個動作與行情服務的單元檔隨 Host 控制包安裝，行情服務的程式與 `tools/bot` 在 Runtime 映像裡；第一次要一次 `upgrade-paired`（條件照 `workspace/decisions/2026-11-12-paper-stage-agent-authority.md` 第一節第 3 項）。指令單要另外照同一份決定的第一節第 7 項更新（change set、逐項比對，只多出這三個動作），更新之前三個動作只有 Owner 能在主機執行。
- 每次換版後，行情服務發現 `/opt/aiql/host-broker/current` 指向的不是自己這一份程式就結束，由 systemd 用新版重啟（每天台北 06:00 也重啟一次）；bot 的容器則繼續用舊映像，`bot-status` 的 `image_current` 會是 `false`，用 `bot-start <名稱>` 換到新版。
- 行情服務啟用著卻起不來時，systemd 每 10 秒重試一次，不會自己放棄，journal 會一直有 `market service not started` 的紀錄。兩種情況會這樣：現行那一份程式裡沒有行情服務（換回舊映像），或兩個 Shioaji 金鑰檔不在（例如 Owner 撤銷重發金鑰）。處理方式都是先 `bot-stop` 每一個 bot（行情服務隨最後一個 bot 停用），原因排除後再 `bot-start`；換回舊映像之前就先停。

bot 自己抓資料（資料工作）：

bot 每天讀的資料原本都是舊 Paper 做自己的判斷之前抓的。資料工作讓主機不靠 Paper 容器也抓得到同一批資料，寫進同一個資料夾（`/srv/aiql/paper/workspace/data/market`）；bot 的程式與讀的位置都沒有變。舊 Paper 還在跑的期間兩邊各抓各的，但讀的是同一個資料夾，所以舊 Paper 有三處會用到資料工作寫的東西：日線（資料工作 07:40 抓到之後，舊 Paper 08:15 的 `data ensure` 用的就是那一份，不再自己向 FinMind 抓；FinMind 在 07:40 沒有資料或連不上時，那一份是同一個指令改抓的期交所備援，舊 Paper 08:15 也不會再試 FinMind），以及舊 Paper 自己 14:00 沒抓到的那一天由資料工作寫的 `tx-basis-<日期>.json`（舊 Paper 的 B1 從隔天早上起讀得到那一天的 TX 13:30 價格、可以照規則判斷；沒有資料工作時，它從那個早上起連續六個交易日記缺資料、不進場，原因見下面「限制」），以及加權指數收盤：舊 Paper 的 B1 和 bot 的 B1 用同一支訊號程式、同一個起點，讀的都是資料工作每天抓的那一份從 2026-01-02 起的整段快照（舊 Paper 自己盤前只抓一天，那一份訊號程式不會選）。所以這一項上線後，舊 Paper 的 B1 也從記 `signal_runtime_failed` 變成照規則判斷，可能開出多日留倉的模擬單；換版時的留倉檢查（`docs/operations/paper-host.md` 換版一節）照常適用。受影響的只有舊 Paper 的模擬判斷與模擬單。舊 Paper 的證據只記檔案的路徑與雜湊，檔是誰寫的要看 `data_job` 那一天 `tx_bars` 的 `source`。

- **怎麼跑。** `aiql-bot-data.timer` 在平日台北時間 07:40、07:50、08:00、14:02、14:12、14:22、14:32、15:12 執行 `aiql-agent-paper bot-data run`（`aiql-bot-data.service`，一次性）。定時器由 `bot-start` 啟用、最後一個 bot 停掉時停用，安裝控制包或換版都不會去開它。每次執行先看：主機沒有做到一半的換版或控制包安裝、主機上有 bot 的容器、現在落在下面三個時段之一、當天是交易日（讀現行映像裡 bot 自己用的那一份 `rules/calendars/taifex-<年>.json`，一天讀一次），有一項不成立就什麼都不抓。它用自己的鎖 `bot-data.lock`，上一次還沒跑完這一次就直接結束；不拿 Paper 的鎖，不碰 Recovery Gate、Context、版本指標（只讀現行映像是哪一個）、Paper 與 bot 的容器（只問 docker 有沒有 bot）、交易排程、gateway。它不在 Agent 的指令單上；改執行時間或加一次執行是 Owner 決定。
- **盤前的公開資料（07:40 到 08:10）。** 和舊 Paper 盤前同一組 Market CLI 指令（`internal/papercontrol/capability_market.go` 的 `syncMarketRoot`）：TMF 日線、TX 日線、電子與金融類股報酬指數，資料要到前一個日曆天；再抓加權指數收盤，從 2026-01-02（B1 訊號設定的 `signal_data_start_date`）到 TX 最近一個收完的交易日整段、存成一份快照（FinMind 還沒有最後那一天時，快照留著但這一項記 `failed`、`taiex_close_not_published`，下一輪再抓）：訊號程式要一份從起點涵蓋到前一天的快照，只有單日的快照接不起來（11/18～11/20 B1 因此記 `signal_failed:taiex_price_index_bounded_snapshot_missing`）。這一項和舊 Paper 不同，舊 Paper 只抓那一天。每個指令在一個一次性的容器 `aiql-market-data-sync` 裡跑，用主機現行的 Runtime 映像。這個容器有網路；只掛行情資料夾（可寫）與 FinMind 金鑰檔（唯讀，和 Paper 容器同一個掛法；主機有這個檔才掛，控制程式只看檔在不在、不開它）；沒有 Shioaji 金鑰、沒有 gateway 與行情服務的 socket、沒有 bot 的帳本與其他主機路徑；檔案系統唯讀，記憶體上限 768 MB、1 顆 CPU、CPU 權重是一般容器的四分之一，主機記憶體不夠時排在 Paper 前面被結束。行情工具的輸出只回到控制程式，不存檔。每樣資料一天最多試 3 次（一輪一次），抓到的不再抓。舊 Paper 自己在 08:15 同步同一個資料夾，所以離 08:10 不到 80 秒就不再開新的指令，每個指令最晚在 08:09:40 被切斷，被切斷或失敗的容器當場移除。
- **B1 的 TX 13:30 歷史（盤前那段的第一輪，以及收盤後 15:05 起的比對那一輪）。** B1 的訊號要前面 60 個有效偏離才判斷，2026-11 以前的 13:30 價格是研究用的 FinMind 逐筆分鐘線（`finmind/FuturesKbars1mFromTick/TX`，FinMind 贊助 2026-11-03 停了之後不再更新），只在開發環境（`/srv/aiql/development/workspace/data/market`）有 2021-01-04 到 2026-10-30 的整段；bot 讀的資料夾沒有，2026-12-03 B1 第一次跑完判斷記的是 `lookback_history_insufficient`，照每天自己擷取的速度要到 2027 年 3 月左右才湊滿。這一步（`internal/papercontrol/bot_data_history.go`，項目 `tx_history`）把開發環境索引裡涵蓋到 2026-01-02（訊號起點）以後的快照，逐檔核對開發環境索引記的 SHA-256 後原樣複製到 Paper 的同一個資料夾、加進它的索引；Paper 已經有的檔與索引項目不改不刪，同名但內容不同的檔記 `tick_history_conflict` 不複製，複製完空間剩不到 256 MB 記 `tick_history_disk_short`。不開容器、不連任何資料來源；補齊之後每天只比對兩份索引。開發環境的項目排在 Paper 自己的項目前面，同一天兩邊都有時讀 Paper 自己那一份；Paper 索引裡有、但檔不在的項目記 `tick_history_files_missing`，不會當成補好。舊 Paper 的名單也讀這個資料集（`capability_market.go` 的 `marketRootTXTick`），所以舊 Paper 若重開，它的 B1 也會讀到補進來的歷史、開始照規則判斷；舊 Paper 2026-11-24 起關著，重開前要記得這一點。收盤後那一輪也跑，是為了收盤後換上這一版的那一天就補好、在 `bot-status` 先看得到，隔天 08:47 B1 判斷前不必等盤前那一輪。
- **收盤後的兩份 K 棒（14:00 到 14:50）。** 向 bot 的行情服務要當天收完的日盤一分鐘 K 棒（`session-evidence` 請求，`tools/market/CLI.md`「行情服務」），走行情服務原本那一條永豐連線、同一個登入身分，不多一條連線。行情服務閒置十分鐘就登出，日盤收盤後通常沒有 bot 在問報價，所以資料工作有請求要送的每一輪都可能讓它重新登入。一輪實際上最多一次（同一輪的兩個請求前後只差幾秒，前一個讓連線斷掉時，後一個會碰上至少 30 秒的等待），平常一天一到兩次（TX 那一份要等舊 Paper 的檔出現、或等到 14:20 之後才問的日子，會落在另一輪）。硬上限是服務自己的：這種請求一天最多向永豐問 6 次，每次最多登入一次，都算在一天 40 次的登入上限裡。這個請求失敗時，下一次登入照樣先等，但不算進連續失敗的次數，bot 晚上自己重新登入的等待不會因此變長。近月與次月照 bot 自己的行事曆規則算（結算日當天起近月是下一個月）。
  - TMF（夜盤價格衝擊的 bot 15:00 用）：存成 `session-evidence/tmf-<日期>-bot-data.json`。bot 讀當天最新寫的一份可用檔；舊 Paper 15:00 自己抓的 `tmf-<日期>-<release>.json` 之後才出現。
  - TX（B1 隔天早上用）：`session-evidence/tx-basis-<日期>.json` 就是舊 Paper 14:00 那一步寫的檔名。那個檔已經在而且可用時，資料工作只拿行情服務的回答和它比對，不改它；不在或不可用時，14:20 之前留給舊 Paper（記 `waiting`／`paper_capture_window`），14:20 起由資料工作寫。近月合約的最後交易日 TX 不抓（`skipped`／`near_contract_expiry_day`），和舊 Paper 相同。
  - 每份一天最多問 3 次；行情服務自己另有上限（同一個請求一天最多問永豐 3 次、合計 6 次，問到的整天從記憶體回答）。檔案屬於容器使用者（10001）、唯讀（0440），資料夾 `session-evidence` 不在時由資料工作建立（0750）。
- **15:12 那一次比對 TMF，並補 B1 的歷史。** 資料工作自己的 TMF 檔和舊 Paper 15:00 抓的那一份，看合約月份與內容雜湊（`session_sha256`）是否相同，只讀兩個檔，不問行情服務。同一輪先做上面的 `tx_history`（那一天還沒成功時才做；第一次補的時候會複製約 50 MB 進 Paper 的資料夾並換掉該資料集的索引）。
- **看結果。** `bot-status` 的 `data_job`：
  - `timer`、`unit`：定時器與服務在 systemd 的狀態。`recorded` 是 `false` 表示還沒有任何一次執行留下紀錄。
  - `last_run`：最近一次執行的時間 `at`、階段 `phase`（`public`、`bars`、`compare`）與結果 `status`：`completed`（做了該階段的事，各樣資料的結果另看）、`nothing_due`（不在時段內）、`no_bots`、`market_closed`、`host_operation_pending`、`stopped`（跑到一半服務被叫停或主機關機），以及做不下去的 `bots_unknown`（docker 沒回答）、`image_unavailable`、`calendar_unavailable`（映像裡沒有今年的行事曆或讀不到）、`market_data_unavailable`（行情資料夾不在）、`state_write_failed`（中途有一次狀態檔寫不進去，那一樣資料就沒有試）。上一次還沒跑完（`busy`）或拿不到鎖（`lock_unavailable`）的那一次只把結果印在 journal，不改狀態檔。
  - `today` 與 `previous`（前一個交易日）：當天是不是交易日 `trading_day`、近月 `near_month`、次月 `next_month`、是不是結算日 `settlement_day`，以及七樣資料 `tmf_daily`、`tx_daily`、`sector_index`、`taiex_close`、`tx_history`、`tmf_bars`、`tx_bars` 各自的 `status`（`ok` 抓到、`failed` 最後一次沒抓到、`skipped` 這一天不抓、`waiting` 還沒輪到）、原因 `code`、行情工具內層的原因 `detail`、試了幾次 `attempts`、最後一次動到它的時間 `at`。兩份 K 棒另有 `source`（bot 讀的那個位置上是誰的檔：`paper` 或 `bot_data`）與 `comparison`（兩邊抓到的內容：`match`、`mismatch`、`different_contracts` 月份不同、`none` 舊 Paper 沒有可用的檔）。這兩欄是當下看到的：在資料工作最後一次動到那一樣資料時記下（TMF 的 `comparison` 是 15:12 那一次）；資料一旦是 `ok` 就不再重看，之後檔案再有變動不會反映在這裡。
  - `code` 是行情工具或行情服務自己的錯誤碼（例如 `finmind_unavailable`、`secret_unavailable`（FinMind 金鑰檔不在）、`data_unavailable`、`day_session_evidence_unavailable`、`session_evidence_window_closed`、`session_evidence_attempts_exhausted`），或控制程式的：`timeout`（指令被切斷）、`container_failed`（docker 開不起容器）、`container_killed`（容器被結束，通常是記憶體）、`tool_failed`、`tool_output_invalid`、`runner_failed`、`out_of_time`、`market_summary_date_invalid`、`tx_daily_unavailable`、`market_service_unavailable`（行情服務沒在聽）、`market_service_no_answer`、`market_service_answer_invalid`、`session_evidence_mismatch`（回答不是要的那一天、那個商品、那兩個月份，或不是收完的正式日盤）、`evidence_write_failed`、`interrupted`（那一次試到一半程式就結束了）。
  - 狀態檔是 `/var/lib/aiql-host/bot-data.json`（0600），只有資料工作寫；`bot-status` 讀它時只轉交認得的欄位與代碼形式的字。
- **抓不到的時候。** 只留下原因代碼，等定時器的下一輪；一天的次數用完就等隔天。它不發告警、不發 LINE、不上鎖、不讓任何 bot 或 Paper 停下來；只有狀態檔寫不進去時這一次執行才算失敗（`bot_data_state_write_failed`，journal 看得到：`journalctl -u aiql-bot-data.service`）。跑到一半服務被叫停（`systemctl stop`、主機關機）時，正在跑的那個指令算一次、它的容器當場移除，還沒開始的不算次數，留給下一輪。舊 Paper 還在跑的期間，它自己抓的那一份照常在。要停掉資料工作：`sudo systemctl disable --now aiql-bot-data.timer`（下一次 `bot-start` 會再啟用它）。要永久拿掉，下一版的控制包要停用定時器並移除兩個單元檔；只把程式拿掉、或裝回不認得資料工作的舊控制包而單元檔還在時，定時器照樣每次執行，每一次都以 `control_arguments_invalid` 結束、不做事，先停用定時器。
- **限制。** 公開資料只在 07:40 到 08:10 抓。那段時間主機沒開機、連不上 FinMind 或證交所，或三次都失敗，那一天 bot 就沒有前一個交易日的資料，會記資料沒到而不進場。日線與類股指數每次要的都是從起始日到前一天整段，缺的日子隔天早上那一輪會一起補；加權指數收盤每次抓整段，錯過的日子下一輪會補上；某一天沒抓到時，B1 讀到的是前一份快照，缺最後那一天的收盤。兩份 K 棒只在 14:00 到 14:50 抓當天的，過了就沒有那一天的檔：夜盤價格衝擊當晚空手。B1 缺了某一天的加權指數收盤或 TX 13:30 價格，那一天的期現價差就算不出來，從隔天早上起連續六個交易日都記 `basis_input_missing`、不進場：訊號要前五個交易日的價差當基準（`strategies/library/tmf-basis-deviation-long/0.1.0.yaml` 的 `baseline_sessions: 5`），缺的那一天要等退出基準才不影響。Owner 要手動補一次時，在時段內執行 `sudo aiql-agent-paper bot-data run`；不在時段內它只回 `nothing_due`。手動那一次還在抓公開資料時碰上定時器的時間（07:50、08:00），定時器那一次回 `busy` 就結束，但服務結束時照例會移除資料容器，手動那一次正在跑的那個指令因此算失敗一次，其餘照常繼續。07:40 到 08:10 之間不要手動執行會同步行情資料夾的舊 Paper 動作（`prepare-input premarket`，以及換版或驗收時的訊號排練；排程的那一次在 08:15，資料工作 08:10 就停手）：兩邊同時改同一份資料的索引 `latest-index.json` 時，其中一邊登記的那一筆可能被另一邊蓋掉（資料檔還在、索引裡沒有）；另一邊那一筆通常是同一段資料，真的缺了由下一次同步補抓。舊 Paper 2026-11-24 關掉之後，這些就是 bot 唯一的資料來源（`workspace/decisions/2026-11-24-old-paper-closed.md`）。
- **換版。** 兩個單元檔隨 Host 控制包安裝，程式在 `aiql-agent-paper` 裡，容器用的是 Runtime 映像，所以第一次要一次 `upgrade-paired`，之後每個 bot 再 `bot-start` 一次（換到新映像，同時啟用定時器）。行情服務的 `session-evidence` 請求在 Runtime 映像裡，換版後行情服務自己用新版重啟。

資料工作 2026-11-18 14:30 隨 `paper-aws-20261118-botdata-037820e3` 上主機。定時器在三個 bot 重開時（14:32～14:33）才啟用，所以那天 14:02～14:32 的四次都沒跑；15:12 那次跑完了（`last_run` 是 `compare`、`completed`），但沒有自己的 TMF 檔可比，`items` 是空的。那天在主機上看到的：行事曆從映像讀得到，答案是 `trading_day` `open`、近月 `202612`、次月 `202701`、`settlement_day` true（11 月契約的結算日）；舊 Paper 15:00 夜盤那一步在結算日照常抓到 TMF 日盤 K 棒（`status` 的 `sessions.night`：`ohlc_complete` 與 `signal_contract_eligible` 都是 true，當晚 `regime_cash` 空手），這個策略要近月離最後交易日超過 2 個交易日（`minimum_trading_days_to_expiry: 2`），所以它用的近月不是當天到期的 202611，而是 202612，和資料工作要的月份相同（從這兩個欄位推得，檔本身沒讀）；三個 bot 加行情服務、資料容器沒在跑時，主機可用記憶體約 1.09～1.12 GB（`MemTotal` 1,879,024 kB）。2026-11-19 是第一個跑滿的一天（14:40～14:44 換成 `paper-aws-20261119-d1ticks-56f065ab`，所以 14:02、14:22 是前一版的資料工作與行情服務做的，15:12 的比對是新版）：四樣公開資料在唯讀檔案系統、`HOME=/tmp` 的資料容器裡都第一次就抓到，07:40 到 07:41 做完；TMF 日盤 K 棒 14:02 那一輪第一次就從行情服務拿到並寫好（`at` 仍是 14:02，一分鐘內），15:12 和舊 Paper 15:00 自己抓的那份比是 `match`；舊 Paper 那天 10:03 起被主機鎖住、14:34 才解開，沒做 14:00 的期現價差擷取，所以 TX 照設計等到 14:20 之後，14:22 第一次就抓到，由資料工作自己寫下 B1 讀的 `tx-basis-2026-11-19.json`（`source` 是 `bot_data`、`attempts` 1；14:02、14:12 兩輪在等舊 Paper、不算次數，是從程式推得），沒有舊 Paper 那份可比；五個 bot 加行情服務、資料容器沒在跑時（15:21）可用記憶體 1,069,240 kB（約 1.07 GB）。2026-11-20（14:25～14:29 換成 `paper-aws-20261120-taiex-723499ec`，所以 07:40 與 14:02 是前一版做的，15:12 的比對是新版）：四樣公開資料 07:40 到 07:41 都第一次就抓到；舊 Paper 14:00 照常自己擷取期現價差，資料工作 14:02 從行情服務拿到的 TX 日盤 K 棒和那份比是 `match`（`source` 是 `paper`，第一次看到 TX 的比對），TMF 14:02 拿到並寫好，15:12 和舊 Paper 15:00 那份比也是 `match`；換版時 Host Broker 的 `current` 換到新版，bot 的行情服務照設計自己結束、10 秒後在新版重啟（`deploy/host-broker/market_service.py` 的 `RELEASE_LINK`），D1 的開盤區間比對在資料工作 14:02 拿到 K 棒時就比完，但結果只記在服務的記憶體裡，重啟後 `bot-status` 只剩 `not_compared`，那天的比對結果沒看到（之後的版本把結果寫進 `/var/lib/aiql-market/opening-window-check.json`，同一個台北日期重啟後讀回，main `215b05a`；在換上那一版之前，換版日要在 14:02 之後、換版之前先讀一次 `bot-status`）；七個 bot 加行情服務、資料容器沒在跑時可用記憶體 14:41 是 1,018,816 kB、15:21 是 1,031,080 kB（約 1.02～1.03 GB）。還沒看到（`not_observed`）的：bot 的容器讀不讀得到資料工作寫的檔（B1 2026-11-20 08:47 在讀加權指數收盤那一步就停了，`taiex_price_index_bounded_snapshot_missing`，資料工作改抓整段後第一次讀是 2026-11-23 08:47；夜盤的 bot 11/19、11/20 15:00:05 都讀到了當天能用的 TMF 檔，但沒有紀錄是哪一份）；資料容器在跑的時候主機的可用記憶體；結算日那兩個月份的 TMF 日盤 K 棒行情服務讀不讀得到、和舊 Paper 那份比是不是 `match`、TX 那天照設計記 `skipped`（下一個結算日 2026-12-16）。開發環境只用一個目錄結構相同的替代映像、對著真的 Docker 跑過（不是 Runtime 映像）：行事曆讀得到；四個抓資料的指令在唯讀檔案系統、掛著金鑰檔的容器裡跑得起來，但開發環境連不到 FinMind 與證交所，只看到它們回報連不上的原因代碼，沒看到抓到資料之後寫檔的那一段；兩份 K 棒是由一個假的行情服務回答，寫出來的檔擁有者與權限照預期，bot 那種容器（使用者 10001、唯讀掛載、沒有網路）讀得到。資料工作與行情服務之間的請求與回答，另外用行情服務真的程式配測試用的替身 SDK、經真的 socket 對過一次（TMF、TX 各一份，存成檔後舊 Paper 自己對這種檔的檢查也接受）；向永豐實際讀整天的 K 棒沒有做過。

還沒在主機上觀察過（`not_observed`），第一個交易日要看的：D1 在 08:35:05 向行情服務預約開盤區間時登入永豐，行情服務從 08:45 起用逐筆成交組 K 棒（`workspace/decisions/2026-11-18-opening-window-from-ticks.md`；預約成功後 `bot-status` 的 `market_service.opening_window_watch` 是 `collecting`，09:00 後是 `complete`，收盤後資料工作抓到 TX 日盤 K 棒時 `opening_window_check` 變成 `match` 或 `mismatch`），09:01:05 取回區間、算訊號與讀報價要在 09:03:00 前做完，否則 D1 當天記 `outside_entry_minute` 不進場（S3、T1、B1、E1 的 bot 只在要進場的日子於 08:47:05 要報價，那一天它才是第一個請求，同樣要在 08:49:00 前做完）；留倉的 bot 抱過夜只看過 E1 一次：2026-11-30 08:47:05 在 40,322 做多，抱過三個夜盤，停損 39,942 沒碰到，12/3 15:00:05 照 `holding_limit_reached` 以買價 41,968 減 2 點滑價成交在 41,966；持有中每分鐘的停損檢查照做，只有 11/30 16:28 與 12/2 09:06 兩次報價超過 60 秒沒更新（`quote_unavailable:quote_stale`），各少看一分鐘。T1、B1 還沒抱過（持有中只在交易日的 08:45 至 13:45 與 15:00 至隔天 05:00 問行情，其他時間不問）；B1 的訊號要讀的 TX 分鐘線、加權指數收盤與期現價差檔，2026-12-03 08:47 在 bot 的容器裡看到讀得到：判斷是 `lookback_history_insufficient`，訊號日 12/2 的價差與前五天基準都齊、同一個契約，算到了偏離那一步，但前面的有效偏離不到 60 個。Paper 資料夾沒有 1～10 月的 TX 分鐘線，PR #317 的資料工作 `tx_history` 會從開發環境補，還沒在主機上跑過；類股相對強弱的 bot 在訊號是做多或放空的日子，除了訊號程式還要在容器裡跑 `market summary` 與 `market indicators` 算市場狀態（讀 TX 日線；訊號程式另外讀證交所類股報酬指數），三支程式加報價要在 08:49:00 前做完，在 bot 的容器裡讀不讀得到、跑多久沒看過，它拿報價裡當盤的開盤價（`open`）算開盤跳空，08:47 那個欄位是不是當天日盤的開盤價也沒看過；夜盤價格衝擊的 bot 讀 `session-evidence/tmf-<日期>-<來源>.json` 當天最新寫的那一份（資料工作 14:02 起寫的 `bot-data`，或 Paper 每天 15:00 夜盤開盤那一步抓的）：2026-11-19 第一晚 15:00:05 第一次就讀到能用的檔、訊號程式在容器裡跑完，判斷 `regime_cash` 空手；用的是哪一份、Paper 那份幾點寫好、訊號程式跑多久（bot 最多等 170 秒，整個進場時段到 15:10:00 前）都沒有紀錄，兩邊那天都沒抓到檔的日子它記 `session_evidence_unavailable` 或 `session_evidence_not_ready`、當天空手；它進場後整個夜盤每分鐘問一次報價，報價裡的當盤最高最低在夜盤是不是夜盤自己的、跨過午夜有沒有照舊、04:50 的出場，也都沒看過；t4g.small（2 GiB）上資料容器在跑時、或幾個 bot 同時抱著部位時的記憶體用量（平常的量已看過：2026-11-18 三個 bot 加行情服務時可用約 1.1 GB，2026-11-19 五個時約 1.07 GB，2026-11-20 七個時約 1.02～1.03 GB）；訊號程式在 512 MB、1 顆 CPU、唯讀檔案系統的容器裡跑多久（跑得起來：2026-11-19 S3、T1 08:47 與夜盤 15:00 都跑完，記下的是訊號程式自己的原因 `signal_contract_changed`、`no_breakout`、`regime_cash`；2026-11-20 D1 09:01 跑完並放空，B1 08:47 跑到訊號程式但停在讀加權指數收盤那一步；E1、類股 2026-11-20 收盤後才開，還沒跑到訊號程式）；journald 的容器 log。bot 容器的參數（唯讀檔案系統、記憶體裡的 `realtime`、三個掛載、權限、STOP 檔的放法）只在開發環境的 Docker 上用一個目錄結構相同的替代映像實際跑過，不是 Runtime 映像。bot 讀的日線、類股指數、加權指數與兩份日盤 K 棒，在資料工作上主機之前只有現行 Paper 每天在抓；資料工作見上面「bot 自己抓資料」。

### 建立

1. AWS 主控台切到 ap-east-2，CloudFormation → Create stack → 上傳 `deploy/aws-host/template.yaml`，stack 名稱 `ai-quant-lab-paper-host`，參數用預設值。stack 會建立 IAM role，要勾選 IAM 確認。
2. 等 `CREATE_COMPLETE`，記下 Outputs 的 `InstanceId`、`ElasticIp`、`DataVolumeId`。
3. 登入：主控台 EC2 → 該 instance → Connect → Session Manager；或在已設定 AWS CLI 與 Session Manager plugin 的電腦執行 Outputs 的 `SessionManagerCommand`。沒有 SSH，也不開任何 port。

### 開機核對

登入後執行並貼回結果：

```
cloud-init status --wait
swapon --show
findmnt /srv/aiql
docker version --format '{{.Server.Version}}' && docker buildx version
curl -s https://checkip.amazonaws.com
curl -s https://ipinfo.io/country
```

預期：cloud-init `done`、`/swapfile` 4G、`/srv/aiql` 是 xfs、Docker 與 buildx 有版本、出口 IP 等於 `ElasticIp`、國別 `TW`。國別不是 `TW` 就停下，不安裝 Paper；之後 `validate-shioaji` 是 Shioaji 是否接受這個 IP 的最終判定。

### 安裝 Paper

照下方「從零安裝」。EC2 上要先準備：

- 以 root clone Repo 到 `/opt/ai-quant-lab`，checkout 要安裝的 `main` 精確 commit。
- Host 控制包要 Go ≥ 1.26.5：從 go.dev 下載 linux-arm64 tarball 解到 `/usr/local/go`，核對官方 SHA-256。
- 映像建置只在盤後（14:00 後到夜盤前，或夜盤收盤後）執行；2 GB 機器靠 swap 完成，過程中 `free -m` 若顯示 swap 用盡或建置被 OOM 結束，改用 t4g.medium（下方「改機型」）。

### 看 Dashboard

Dashboard 只聽主機的 `127.0.0.1:8088`，對外只經 Cloudflare Tunnel `ai-quant-lab-dashboard` 的 `https://paper.aiquantstack.com`，前面由 Cloudflare Access 登入（只允許 Owner email；`workspace/decisions/2026-10-30-dashboard-cloudflare-access.md`）。

1. Cloudflare Zero Trust → Access → Applications：self-hosted application，網域 `paper.aiquantstack.com`，Policy 只允許 Owner email。記下 Application Audience (AUD) Tag 與 team 網域（`<team>.cloudflareaccess.com`）。
2. 主機：`/etc/aiql/secrets/DASHBOARD_CLOUDFLARE_ACCESS`（root、0400）寫入 `{"team_domain":"<team>.cloudflareaccess.com","audience":"<AUD>","allowed_email":"<Owner email>"}`。
3. 依下方「Dashboard 另行建置與安裝」做 `release-dashboard`。
4. 主機安裝 `cloudflared`，以 tunnel 的 token 跑一個副本（Cloudflare 的「新增副本」），Public Hostname 指 `http://localhost:8088`。同一條 tunnel 不得在其他機器留副本，否則請求會被分到別台。
5. 驗證：`node scripts/dashboard.mjs probe`（每個路徑都要被 Access 擋下），`aiql-agent-paper status` 的 `dashboard.health` 為 healthy。

主機上臨時查看也可以 port forwarding，但沒有 Access 的 JWT 時 Dashboard 只回 403／401：

```
aws ssm start-session --region ap-east-2 --target <InstanceId> --document-name AWS-StartPortForwardingSession --parameters portNumber=8088,localPortNumber=8088
```

### 改機型

先 `safe-close` 或依 `paper-ops` 讓 Paper 暫停且空手，記錄 `paper_was_active`；CloudFormation 更新 stack 的 `InstanceType`（t4g 之間改型號只會停機再開，磁碟、EIP 不變）；開機後 `status` 核對，再依 `paper-ops` 恢復。

### 換機與災難回復

1. 讓 Paper 安全暫停且空手（無法登入時跳過，Paper 本來就停了）。
2. 用最新的資料磁碟快照，以新的 stack 名稱建立 stack 並填 `DataSnapshotId`；新機開機後 Paper 保持停止。
3. 依「從零安裝」重建控制面與秘密，`recovery-status` 與 Broker Reconcile 完成前不得恢復 Paper（見「Recovery」）。
4. 確認新機正常後再刪舊 stack。`DataVolume` 刪除時會留最後快照。

根磁碟上的 `/var/lib/aiql-host`（Recovery Gate、告警）不在資料磁碟；需要它時從同一時間的根磁碟快照取回。

### 撤除

Paper 先 `safe-close` 並確認零部位與對帳，主控台關掉 instance 的 termination protection，再刪 stack。

### 費用

估計每月約 US$25（t4g.small 運算約 14、公用 IPv4 約 3.7、gp3 60 GiB 約 6、快照 1–2；t4g.medium 合計約 39）。數字由同區 t4g.medium 的實際月費推算，以 Cost Explorer 為準。

## 家用主機（搬遷中）

Owner 2026-12-03 決定離開 AWS，改在自己的 Windows 筆電（WSL2 的 Ubuntu 24.04，distribution 名稱固定 `aiql-paper`、不設為預設；amd64、家用台灣 IP）跑 Paper 主機（`workspace/decisions/2026-12-03-home-paper-host.md`、`workspace/plans/2026-12-03-home-host-migration.md`）。切換完成前 EC2 照常運行；切換後本節取代上面的「AWS EC2 主機」與下面的「共用研究機」。

- Windows 端：筆電沒有系統管理員權限，Owner 在一般 PowerShell 執行一次 `powershell -ExecutionPolicy Bypass -File deploy\home-host\windows-setup.ps1`：插電時不睡眠、闔上螢幕不動作，`.wslconfig` 給 WSL 12 GiB 記憶體（所有 distribution 共用同一台 VM）且不閒置關閉，安裝 `aiql-paper`（不設為預設），並建 Owner 登入時叫醒它的排程工作 `aiql-paper keep running`。沒有管理員權限就不能在登入前執行：重開機或更新後，要等 Owner 登入 Windows，bot 才會恢復。之後 `wsl -d aiql-paper` 建自己的 Linux 帳號。
- 這個 repository 是私有的：`base` 之前先以 root 建 `/root/.ssh/aiql_deploy`、把公鑰加成唯讀 deploy key、把 repository clone 到 `/opt/ai-quant-lab`，再從那裡執行設定程式。git 走 `ssh.github.com` 的 443 埠，因為有些網路（例如公司）擋 22 埠。
- 準備：以 root 依序執行 `deploy/home-host/setup-home-host.sh base`、`clone`、`runner`、`backup`，`check` 看現況。之後照「從零安裝」安裝 Paper；秘密與 Owner 專屬動作照舊只由 Owner 做。
  - `base`：WSL 先寫 `/etc/wsl.conf`（systemd、不掛 Windows 磁碟、不能執行 Windows 程式，第一次會要求 `wsl --shutdown` 後重跑），裝套件與 Docker，建記憶體上限為三分之一（最多 4 GiB）的建版容器 `aiql-build`，needrestart 只列出不自動重啟服務，建 `aiql-runner`、sudo 入口、runner 檢查程式與唯讀 deploy key（印出公鑰，由 Owner 加到 Settings → Deploy keys）。
  - `runner`：提示輸入註冊 token（Owner 在 Settings → Actions → Runners 複製，不放在指令列），下載並核對官方 runner，每次重裝都刪掉舊目錄重新解開；systemd drop-in 設 `ACTIONS_RUNNER_HOOK_JOB_STARTED=/usr/local/sbin/aiql-runner-job-check.sh`。runner 會自己更新，主機要保持上線。
- Agent 指令：`host-command.yml` 的 `host=home` 在主機的自架 runner（標籤 `aiql-home`，以 `aiql-runner` 執行，只往外連 GitHub、不開 port）執行 `sudo /usr/local/bin/aiql-agent-host-command <action> [<argument>]`。
  - runner 對每個 job 先跑檢查程式：只接受 `main` 上 `host-command.yml` 的 `send-home`、`workflow_dispatch`、Owner 帳號觸發（同 AWS 角色信任的條件），其他 workflow 或分支的 job 在第一步之前就失敗。
  - 入口是 `aiql-runner` 唯一能以 root 執行的檔，以乾淨環境執行；白名單與參數規則和 SSM Document 相同，只是沒有 `research-export`、`research-import`、`import-release`、`import-dashboard`，多了 `build-release`。
- 建版：`build-release <40 字元 commit>` 在背景的 systemd 單元 `aiql-build-release-<commit12>` 執行，不佔住 runner；第一次回 `started`，之後回 `building`、`failed`（附 log 結尾，下一次會重建）或建好的紀錄。`aiql-agent-deploy` 只建 `origin/main` 上、不早於上一次的 commit，平台跟著本機，在 `aiql-build` 容器裡建；原始 log 在 `/var/lib/aiql-host/build-logs/<commit12>.log`（root、0600）。紀錄與 `import-release` 一樣寫進 `/opt/aiql-paper-build-<commit12>/agent-build.json`；之後的 `prepare-daily`、`upgrade-paired` 不變。
- 備份：`aiql-home-backup.timer` 每天 02:00 把 `/srv/aiql` 與 `/var/lib/aiql-host` 複製到 `/srv/aiql-backup/<日期>`，留 7 份：每個 SQLite 資料庫（看檔頭認，不看檔名）用線上備份，其餘（含事件鏈的 mark 檔）打成一包；空間不夠或任一步失敗，單元就失敗。不含 `/etc/aiql/secrets`。
- 開發用的 Agent 不進這個 distribution：guard 擋 `wsl -u root`／`-u aiql-runner`、沒有用 `-d` 指名其他 distribution 的 `wsl` 指令、任何提到 `aiql-paper` 的 `wsl`、從 Windows 讀 `\\wsl.localhost\aiql-paper`、`/etc/aiql/secrets`，以及匯出、匯入、移除或改預設 distribution（含 `wslconfig /setdefault`）；`wsl --shutdown`／`--terminate` 要確認。`base` 把 distribution 的預設使用者設成 Owner 自己的 Linux 帳號，拒絕 root 或在 `docker` 群組（等同 root）的帳號。
- 建版逾時：`aiql-build-release-<commit12>` 最多 90 分鐘。BuildKit 映像釘在 `moby/buildkit:v0.35.1` 的 digest。備份失敗時 `aiql-alert` 會在 journal 留一行。
- 第一次在主機上執行的每一項都還是 `not_observed`。

## 共用研究機

研究機 `i-00a653885562dc4aa`（ap-east-2，t3.xlarge amd64，閒置 60 分鐘自動關機）屬於 crypto-quant-lab，兩個專案共用。研究機上沒有也不得放任何 Shioaji、FinMind、OpenAI 或 Dashboard 秘密，也不跑 Paper。

| 項目 | ai-quant-lab | crypto-quant-lab |
| --- | --- | --- |
| Linux 使用者 | `aiql-research` | 維持現狀 |
| 目錄 | `/opt/ai-quant-lab-research`（0750，`aiql-research` 擁有） | `/opt/crypto-quant-lab` |
| 容器與映像名稱 | `aiql-research-` 開頭 | 維持現狀 |
| 資源上限 | 每個容器 `--memory 8g --cpus 2` | 維持現狀 |

- 不讀、不改、不停對方的目錄、容器、映像、cron、IAM、Security Group 與自動關機設定。
- 兩邊共用同一個 Docker daemon，`docker` 群組等同 root：帳號與目錄分開只防誤操作，不是安全隔離，所以研究機永遠不放交易秘密。
- 研究機是 amd64、Paper 主機是 arm64；研究映像以同一 commit 在研究機另建（`bash scripts/build-runtime-image.sh --platform linux/amd64 --tag aiql-research-runtime:<sha>`）。跨架構比對以 SHA 與數值容差核對，不假設逐位元相同。
- 研究機的結果只算探索證據；凍結重跑照舊在 Paper 主機 Development（`workspace/decisions/2026-10-30-research-host.md`）。

### 一次跑研究的流程（Agent 執行）

資料與結果經專案 bucket `ai-quant-lab-artifactbucket-rmywyeyqr838` 的固定 key 搬運，每次用 Agent 產生的短效預簽網址；兩台主機都沒有 AWS 權限，也不需要。請求都是 base64url JSON。

1. 開機研究機（`ec2:StartInstances`），`status` 看映像、執行中的工作與閒置計時器。
2. `prepare <commit>`：只接受 `origin/main` 上的 commit；建 `aiql-research-runtime:<commit>`，並把入口換成該 commit 的版本。研究用的 Candidate 草稿與 Config 先 commit 再跑，所以每次 Run 都綁一個 commit。
3. Paper 主機 `research-export {"schema_version":1,"batch_id":<資料批次>,"url":<PUT transfers/research/data/<資料批次>/data.tar.gz>}`：打包 Development 的 `workspace/data/market`，回傳 `sha256`。
4. 研究機 `sync-data <資料批次>:{"schema_version":1,"url":<GET 同一 key>,"sha256":…}`：核對 sha256、只接受 `market/` 下的一般檔案，解到 `/opt/ai-quant-lab-research/data/<資料批次>`。
5. 研究機 `run-tool <批次>:<資料批次>:<Tool 請求>`：與 Paper 主機 `run-tool` 同一種請求，在新的容器（`--network none`、`--memory 8g --cpus 2`、label `research-job=ai-quant-lab`）裡跑；Run 寫進 `batches/<批次>/runs`，輸出檔寫進 `batches/<批次>/exports`。工作開始時取消閒置計時器，結束時機器上沒有任何容器在跑才重設 60 分鐘。
6. 研究機 `upload-runs <批次>:{"schema_version":1,"url":<PUT transfers/research/runs/<批次>/runs.tar.gz>}`：只打包 `bt-<20 hex>.json`，回傳 `sha256`。
7. Paper 主機 `research-import {"schema_version":1,"batch_id":<批次>,"url":<GET 同一 key>,"sha256":…}`：核對 sha256，新 Run 複製進 Development container，內容不同的同名 Run 回報 `conflicting_runs`、不覆寫，最後 `backtest trial-history --import-existing` 寫入試驗紀錄。
8. 用完 `cleanup <批次>`、`cleanup <資料批次>`，並刪掉 bucket 上這兩個物件（`transfers/` 前綴，Agent 的邊界允許刪除）。

### 替 Paper 主機建置（Agent 執行）

Paper 主機是 arm64，研究機是 amd64：Go 與前端在原生速度編譯，其餘 arm64 stage 以 QEMU 模擬。研究機（Amazon Linux 2023）的 arm64 binfmt 註冊在關機後就消失，所以 `build-paper` 發現 `/proc/sys/fs/binfmt_misc/qemu-aarch64` 不在時，先以釘住 digest 的 `tonistiigi/binfmt` 映像（`--privileged`）重新註冊；仍然沒有就回 `arm64_emulation_missing`。註冊是整台機器共用的，只多了執行 arm64 程式的能力，不影響 crypto 的 amd64 工作。

1. 建好之後才產生預簽網址（15 分鐘內有效）：PUT 給研究機、GET 給 Paper 主機，key 為 `transfers/paper/builds/<commit12>/runtime-image.tar.gz` 與 `host-control.tar.gz`。
2. 開機研究機，`build-paper <commit>`：只接受 `origin/main` 上的 commit；在 `/opt/ai-quant-lab-research/paper-builds/<commit12>` 建 worktree，以 `build-runtime-image.sh --platform linux/arm64 --tag aiql-paper-runtime:<commit12>` 建映像，以 Dockerfile 的 `host-control` target 建控制包（研究機不需要 Go），保留兩個檔案並回傳 `image_id`、`image_sha256`、`bundle_sha256`。建置 log 在 `<commit12>.out/build.log`。建置比預簽網址的效期（連接器最多 15 分鐘）長，所以上傳另外一次呼叫：`build-paper <commit>:{"schema_version":1,"image_url":<PUT>,"bundle_url":<PUT>}` 上傳已建好的檔案（還沒建就先建），上傳後刪掉映像壓縮檔；不用連接器時改送 `host-command.yml` 的 `research` / `build-paper-upload <commit>`（一定先建好再送，否則建置會用掉網址效期）。閒置計時器的規則同研究工作。
3. Paper 主機 `import-release <commit>:<請求>`（見上）；不用連接器時改送 `paper` / `import-release-from-build <commit>/<image_id>/<image_sha256>/<bundle_sha256>`，四個值取自 `build-paper` 的結果。
4. 刪掉 bucket 上 `transfers/paper/builds/<commit12>/`。換版的條件見 `workspace/decisions/2026-11-12-paper-stage-agent-authority.md` 第一節第 3 項（不符合時仍要 Owner 對該次動作的核准）；單獨安裝控制包（`install-control`）仍要 Owner 對該次動作的核准。換版時帳戶要空手，或只留著帳本上的多日部位（見下方「切換」）。

只更新 Dashboard 時：研究機 `build-dashboard <commit>`（worktree 在 `dashboard-builds/<commit12>`，以 Dockerfile 的 `dashboard` target 建 `aiql-dashboard:<commit12>`，只接受 `org.aiql.component=dashboard`、`linux/arm64` 的結果），再以 `build-dashboard <commit>:{"schema_version":1,"image_url":<PUT dashboard-image.tar.gz>}` 上傳，Paper 主機 `import-dashboard <commit>:<請求>`，最後刪掉 bucket 上的物件。

研究機（classic 映像儲存）與 Paper 主機（Docker 29、containerd 映像儲存）的 image ID 算法不同（2026-10-30 實機確認），所以 `import-release` 以映像檔的 OCI index 把兩個 ID 綁在一起核對，並記錄本機 ID。

### 一次性安裝（Owner）

1. 主控台建立 stack `ai-quant-lab-research`（`deploy/aws-research/template.yaml`），更新 `ai-quant-lab-paper-host`（新子指令）與 `ai-quant-lab-codex-development-access`（參數 `ResearchHostInstanceId` 預設就是研究機）。
2. 研究機以 Session Manager 執行（帳號與目錄已建立的話第一段會說已存在，照常往下）：

   ```
   sudo useradd --system --create-home --home-dir /opt/ai-quant-lab-research --shell /usr/sbin/nologin aiql-research
   sudo chmod 0750 /opt/ai-quant-lab-research
   sudo install -d -m 0700 -o aiql-research -g aiql-research /opt/ai-quant-lab-research/.ssh
   sudo -u aiql-research ssh-keygen -t ed25519 -N '' -C aiql-research-box -f /opt/ai-quant-lab-research/.ssh/aiql_deploy
   echo "github.com ssh-ed25519 AAAAC3NzaC1lZDI1NTE5AAAAIOMqqnkVzrm0SdG6UOoqKLsabgH5C9okWi0dh2l9GKJl" | sudo -u aiql-research tee /opt/ai-quant-lab-research/.ssh/known_hosts
   sudo cat /opt/ai-quant-lab-research/.ssh/aiql_deploy.pub
   ```

   最後一行印出的公鑰，在 GitHub 的 `hauwei1108/ai-quant-lab` → Settings → Deploy keys 加入（只勾讀取）。
3. 接著執行：

   ```
   sudo -u aiql-research env HOME=/opt/ai-quant-lab-research git -c core.sshCommand='ssh -i /opt/ai-quant-lab-research/.ssh/aiql_deploy -o UserKnownHostsFile=/opt/ai-quant-lab-research/.ssh/known_hosts' clone --quiet git@github.com:hauwei1108/ai-quant-lab.git /opt/ai-quant-lab-research/repo
   sudo -u aiql-research git -C /opt/ai-quant-lab-research/repo config core.sshCommand 'ssh -i /opt/ai-quant-lab-research/.ssh/aiql_deploy -o UserKnownHostsFile=/opt/ai-quant-lab-research/.ssh/known_hosts'
   sudo install -d -m 0755 /opt/ai-quant-lab-research/bin /opt/ai-quant-lab-research/etc
   sudo install -m 0755 /opt/ai-quant-lab-research/repo/deploy/research-host/aiql-research-entry /opt/ai-quant-lab-research/bin/aiql-research-entry
   sudo docker buildx version
   ```

   最後一行要印出版本；印不出來就停下來回報（`prepare` 要用 buildx）。

## 從零安裝

Owner 依序執行。每一步的輸出都先看 `status` 與 `error_code`，失敗就停在該步。

1. **建置 Runtime 映像**：在乾淨的 checkout（工作樹等於 HEAD）執行 `bash scripts/build-runtime-image.sh`。最後一行 JSON 的 `image_id` 就是之後所有命令用的 `<image>`。
2. **建置 Host 控制包**：`python -B scripts/build-host-control.py --output host-control.tar.gz`（預設本機架構，`--arch amd64|arm64` 可指定）。輸出的 `sha256` 是包的身分；把包解到一個空目錄。
3. **設定檔草稿**：在解包目錄內寫 `host-control.conf`（第 4、5 步都在這個目錄執行），只有三行、單引號：

   ```
   PROJECT_NAME='ai-quant-lab'
   CONTROL_BUNDLE_SHA256='<第 2 步的 sha256>'
   SECRETS_DIR='/etc/aiql/secrets'
   ```

4. **主機帳號與目錄**：`sudo ./aiql-agent-paper bootstrap-host --config host-control.conf`。建立群組 `aiql-runtime`（10001）、使用者 `aiql-broker`（10002）與目錄權限；可重複執行，不碰容器、單元、秘密或指標。
5. **安裝控制面**：`sudo bash ./install-control host-control.conf`。安裝 `aiql-agent-paper`、systemd 單元（watchdog、boot secrets、Host Broker、LINE 通知與 Plan 產生的交易單元）與設定檔 `/etc/aiql/host-control.conf`。交易 timers 維持 disabled。
6. **秘密進 tmpfs**：`sudo aiql-agent-paper refresh-secrets`。
7. **第一個 Paper**：`sudo aiql-agent-paper bootstrap <image> <第一份 daily Context 的絕對路徑>`（兩個參數都必填）。它從映像抽出並啟動 Host Broker、以模擬帳戶驗證 Shioaji、安裝 Context、啟動 Paper container、建立 Live skeleton、寫指標。已有 Paper 的主機會被拒絕，所以沒有 Context 的安裝無法補救，命令直接回 `bootstrap_context_required`；之後的映像走下方的發布。

   第一份 Context 是 Paper 的範圍與效期，之後每個 Release 的 Context 都由 `prepare-daily` 從活動 Context 推導（範圍與效期沿用，策略名單由 Runtime 依 Repo 的策略狀態重算）。它的內容是 Owner 的決定：Agent 可以起草，Owner 核准後 commit 進 Repo（例如 `workspace/context/`），再把同一份檔案傳給 `bootstrap`。欄位必須剛好是：`daily_context_schema_version` 1、`context_id` `paper-daily-selection`（名稱沿用，已不是「每天選一個策略」）、`task_id`（識別字，通常也是 `paper-daily-selection`）、`mode` `paper`、`status` `active`、`product` `TMF`、`execution_session` `day`、`maximum_total_contracts` 1、`maximum_planned_loss_twd` 4000（兩者都是每個策略的上限：每個策略 1 口、計畫虧損 4000；欄位名沿用，帳戶合計上限在 Portfolio Policy）、`not_before` 與 `expires_at`（RFC 3339，效期要涵蓋要跑的交易日）、`operational_release_id`、`exact_image_digest`（第 1 步的 `image_id`）、`decision_sha256`（`workspace/decisions/2026-09-23-portfolio-runtime-paper-activation.md` 的 SHA-256）、`roster_reference`（`{"path":"workspace/automation/runtime-control/rosters/<名稱>.json","sha256":...}`）、`plan_reference`（`workspace/automation/definitions/paper-day-plan-4.0.0.yaml` 與它的 SHA-256）、`simulation` true、`live_effect` `none`。Roster（`paper_roster_schema_version` 1 與 1 到 16 個策略）的內容同樣由 Owner 核准、核准來源在 Repo 版本化；Runtime 只從主機讀它，所以 Owner 以 root 把同一份檔放在 `/srv/aiql/paper/workspace/automation/runtime-control/rosters/<名稱>.json`（owner uid 10001，例如 `install -o 10001 -g 10001 -m 0644`：`aiql-runtime` 只是群組，沒有同名使用者；這個目錄是主機工作副本，不進 Git）。`bootstrap` 與 `status` 只核對結構，decision、plan 與 roster 的綁定第一次在 `prepare-daily`／`migrate-daily` 驗證。
8. **核對**：`sudo aiql-agent-paper status`。第一次 `migrate-daily` 之前還沒有 Portfolio Program，所以頂層是 `status=unknown` 加 `reason`（剛 bootstrap 時是 `context_file_unavailable`；沒有活動 Context 時是 `portfolio_context_unavailable`），這是預期的，不是失敗。頂層不是 `observed` 時整體一律是 UNKNOWN，Runtime 不可恢復；改核對同一份輸出的 `gate_present` 為 false、`timers` 的每個交易 timer 都是 disabled／inactive，以及 `host` 區塊：Paper running healthy、Live created 或 exited（`live_skeleton_stopped=true`）、Host Broker active。
9. **第一次啟用**：依下方「發布 Portfolio Paper」準備候選並 `migrate-daily`。建議第一次用 `<release-id>/paused-validation-YYYY-MM-DD`，確認後再一般切換。

Dashboard 另行建置與安裝：Agent 走研究機的 `build-dashboard` 與 Paper 主機的 `import-dashboard`（下方「替 Paper 主機建置」）。Owner 手動時：`docker buildx build --file deploy/container/Dockerfile --target dashboard --load -t aiql-dashboard:local .`，以 `docker image inspect --format '{{.Id}}' aiql-dashboard:local` 取 image ID 後 `sudo aiql-agent-paper release-dashboard <dashboard image>`。它只替換 Dashboard 自己的單元、runner 與指標，失敗時恢復原狀並回報 `original_restored`。

## 發布 Portfolio Paper

取代原本的 `paper-release.yml`。只發布已合併到 `main` 的精確 commit，而且與變更相稱的測試由做部署的 session 在這個 commit 上跑過並通過，不等 GitHub Actions（`.claude/rules/deploy-ci.md`「部署」）。

2026-11-24 起舊 Paper 的交易排程關著（`workspace/decisions/2026-11-24-old-paper-closed.md`）。換版每次先問 Owner，用 `upgrade-paired`，舊 Paper 換完照樣停著。下面第 5 步一般的 `migrate-daily <release-id>` 會把排程重新打開，不要用。

1. 在該 commit 的乾淨 checkout 執行 `bash scripts/build-runtime-image.sh`，記下最後一行 JSON 的 `image_id`、`platform` 與 `source_sha`。可用 `python -B scripts/release-scope.py --base <上一版 commit>` 列出受影響的範圍；它只供盤點，不授權發布。
2. `sudo aiql-agent-paper status`：記錄 `paper_was_active`、完整交易 timer set、目前 image 與 Context。
3. Host 控制包有變更時，先依「更新 Host 控制包」安裝。
4. 準備候選（不暫停 Paper）：

   ```
   request=$(python3 -c 'import base64,json,sys; print(base64.urlsafe_b64encode(json.dumps({"release_id":sys.argv[1],"image_digest":sys.argv[2]},separators=(",",":")).encode()).decode().rstrip("="))' '<release-id>' '<image>')
   sudo aiql-agent-paper prepare-daily "$request"
   ```

   活動 Context 已被 safe-close 移除時，在 JSON 加上 `source_release_id`（前一個候選的 Release ID）。預期 `status=portfolio_candidate_prepared`、`paper_changed=false`。

5. 切換：`sudo aiql-agent-paper migrate-daily <release-id>`，程式不限時間（2026-10-29 Owner 決定拿掉 08:15–13:59 的時窗）；Agent 自己換版的時間、次數與其他條件見 `workspace/decisions/2026-11-12-paper-stage-agent-authority.md` 第一節第 3 項與第六節，其他時間的換版先問 Owner；程式仍要求沒有活動或未知委託、沒有 Gate 與 pending 操作，帳戶則要空手，或只留著多日策略的部位：當日那一格是空的，而且券商各月份的淨部位（口數與方向）等於帳本上多日策略的部位（多一口、少一口、方向相反都拒絕，回 `paper_not_flat_before_pause`）。留倉部位不會被平掉，換版後由新版的同一個策略繼續看停損與持有天數；新版的 Program 沒有那個策略時換版失敗（`paper_carried_lot_strategy_absent`）並回到原版。換版失敗而留下 Gate 時，帶著部位的解鎖仍只有 Owner 能做。盤中切換時，當天已接受的盤前決策綁定舊 Release，新 Runtime 不會依它進場，Dashboard 的當日執行證據會因 Release 不同顯示 unknown（08:15–08:35 舊版還沒接受決策就切換時，新版會自己做盤前決策並可能正常進場）；若當天有選到策略，建議仍等收盤後再切。成功時 `status=portfolio_paper_configured`、`timers_enabled_active=true`；`<release-id>/paused-validation-YYYY-MM-DD` 成功時是 `portfolio_paper_configured_paused` 且 timers 保持 disabled。`runtime_started` 與 `full_cycle_completed` 一律是 `not_observed`。
6. 再一次 `status` 核對，然後更新 `workspace/releases/paper-current.yaml`（schema 2：`installed: true`、`release_id`、`source_sha`、`runtime_image.image_id`、`runtime_image.platform`、`host_bundle_sha256`、`installed_at`）並 commit、push。

其他發布：

- 只換映像、沒有新的 daily 候選：`sudo aiql-agent-paper verify-runtime <image>`，成功後 `sudo aiql-agent-paper release <image>`。
- Development：`sudo aiql-agent-paper release-development <image>`。只動 Development，前後核對 Paper 的保護狀態。
- 終態不明（`recovery_required=true` 或命令中斷）：不得重送。先 `status` 與 `recovery-status`，再 `sudo aiql-agent-paper recover-release <原 pending 的 exact image>`。

已知失敗由同一個 Go transaction 恢復原 image、Context、Host 檔案與 timer set；終態不明時保留 pending 與 Recovery Gate。行為的正式描述在 `.claude/rules/paper-runtime.md`「計畫性暫停與恢復」。

## 更新 Host 控制包

1. 依 `paper-ops` 讓 Paper 暫停且空手（安裝程式要求 Paper 已暫停且閒置），記錄 `paper_was_active`。
2. 建置新包並解到新的空目錄，把原本的 `host-control.conf` 複製進去，再把 `CONTROL_BUNDLE_SHA256` 改成新包的 sha256。
3. 在新包的解包目錄執行 `sudo bash ./install-control host-control.conf`。Installer 保存原 bytes、模式與 owner，替換失敗時復原；相同內容的重裝不改變任何東西。
4. `status` 核對 `control.bundle_sha256` 與 binary sha256，之後依 `paper-ops` 在同一任務恢復 Paper。

Host 控制包與 Runtime 必須一起換、而 Paper 正在跑時，用成對升級：`python -B scripts/paper-upgrade-request.py …` 產生七欄位請求檔（效期最多 30 分鐘），再 `sudo bash ./install-control host-control.conf <request.json>`；終態不明時以同一份請求 `sudo bash ./install-control host-control.conf <request.json> recover`。Go 端是 `deployment_upgrade.go`、`install_paired.go` 與 `deployment_recover.go`；`paper_was_active` 決定成功後是否恢復交易 timers。

## 主機動作

Owner 以 `sudo aiql-agent-paper <action>` 執行。降低風險的動作不等待任何規劃、審查、Git 或通知。

### 狀態與觀察

- `status`：控制包與 binary sha256、Host Broker（active、release）、Paper／Live／Development container 的狀態與 health、Live skeleton 是否停止、交易與輔助單元的 load／enabled／active 與最後結果、Dashboard 健康、未確認告警、LINE 通知上次檢查的時間與當日、當月已發則數（`line_notify`，只讀它自己的狀態檔，不開秘密檔）。只有活動 Release 的完整交易 timer set 全部 `disabled` 加 `inactive` 才是安全暫停；缺失、混用或讀取失敗回報 `unknown`。
- `logs <paper|live|development> <行數>`：容器 log 的最後幾行（1 到 9999）；也可直接 `journalctl CONTAINER_NAME=<容器>`。
- `timeline <YYYY-MM-DD>`：去敏的一日時間線；依 `next_offset` 用 `YYYY-MM-DD/OFFSET` 續讀到 null。`event_count` 是全日事件數，單頁不能代表整日。單筆超過 12KB 的事件只保留身分、階段、結果與完整事件的雜湊與大小。`YYYY-MM-DD/signal` 以唯讀方式讀已接受盤前決策的原始訊號與未進場原因。`YYYY-MM-DD/report` 會查券商並追加 SQLite，不是唯讀。`YYYY-MM-DD/control[/OFFSET]` 讀 Host 控制事件（見上方「Host 控制事件」），同樣依 `next_offset` 續讀。`YYYY-MM-DD/judgments[/OFFSET]` 只讀該日的每策略判斷（stage `paper.strategy_judgment`，獨立分頁，不混進主時間線）。兩種列：`phase: premarket` 是 08:15 的日盤候選各一筆，由 Runtime 在接受盤前決策時寫（fallback 的日子也寫，`reason` 為 `not_evaluated` 並帶 `fallback_reason`；進了 Decision 的腿是 `decision_leg`，這一列永遠 `entered: false`，因為單還沒下）；`phase: entry` 是各策略進場分鐘的結果，由 Host 在該分鐘的 tick 全部做完、釋放交易鎖之後才經 Runtime `paper-day record-judgment` 寫入：08:47 `open-daily` 的每一條腿一筆（`entry_filled`／`entry_submitted`／`entry_held` 為 `entered: true`，Risk 拒絕帶原因碼）、E1／T1／B1／D1 各一筆（現金原因或進場結果；`entry_terminal_unknown` 永遠不算進場）。每筆只有固定 token：`strategy_id`、`strategy_version`（Runtime 連名單都答不出來時為 `unknown`）、`lane`、`phase`、`raw_signal`／`effective_signal`（long／short／flat）、`entered`、`reason`、`signal_id`、`artifact_sha256`、`source`。寫入不在任何交易路徑上：tick 以錯誤結束（例如委託終態不明，接著跑失敗歸零）時不進容器，改把同一組 token 寫成 Host control 事件 `portfolio.strategy_judgment`／`strategy_judgment_unrecorded`（`cause: tick_failed`），寫入失敗亦同（`cause: record_failed`）；兩者都不改交易結果。同一分鐘手動重跑 tick 會多一列。
- `line-notify status`、`line-notify test`：只由 Owner 在主機執行（會讀 `/etc/aiql/secrets`，不進 Agent 指令單）。`status` 回報兩個 LINE 檔各是 `present`／`missing`／`invalid` 與計數；`test` 發一則測試訊息。`line-notify run` 是 timer 每分鐘執行的檢查。見「LINE 通知」。
- `recovery-status`：所有 Paper 交易 timers 安全暫停時，以獨立的唯讀 Simulation Context 讀取去識別的部位與委託總數後立即移除；不送委託、不清除 Gate。

### 降低風險與恢復

- `deactivate`：停用交易 timers。
- `safe-close`：先擋新風險並暫停 Paper 排程，經既有 Risk／Broker 出口取消並歸零 Day 與 MultiDay lane，再核對 canonical reconcile 與真實 Snapshot 的零部位、零活動與零未知委託。只有原 producer 已終止、沒有 pending、綁定未變時才退休自己的活動 Context；部分成功與未知結果保留 Context 與 Gate 並回報失敗。
- `recovery-order <client_order_id>`：所有交易 timers 安全暫停時，確認一筆精確 `agent-paper-replay-*` 模擬委託；仍掛單時只取消該單，已成交時回報失敗並改走安全平倉。
- `portfolio-recover <base64url 請求>`：Portfolio 恢復。直接帶請求的這個動作永不進指令單，由 Owner 在主機執行。空手解鎖後的重開排程（只有 verify 與 resume）會另外做成指令單的固定動作，由 Agent 依 `workspace/decisions/2026-11-12-paper-stage-agent-authority.md` 第一節第 2 項執行；`repair`、`recover-repair` 與 no-context 模式照舊只由 Owner 在主機執行。`mode=verify` 在交易 timers 停用時重新查真實零部位（Owner 直接下時，也接受只留著與帳本相符的多日部位）、零活動／未知委託與 canonical reconcile，不改 Gate 或 timers；`mode=resume` 只在同一批准範圍與完整安全證據成立時啟用唯一 Portfolio tick timer。`mode=repair` 與 `recover-repair` 是已成交日盤委託的成對修復。請求效期最多 10 分鐘，欄位以 `internal/papercontrol/recovery.go` 為準。
- `recover-stale-context`：所有交易 timers 安全暫停、活動 Runtime Context 已移除、即時確認零部位後，移除失敗殘留的 Broker／Market Context；無法證明零部位時保留並失敗。
- `complete-recovery`：只在完成 Broker 安全確認後清除 Recovery Gate；Paper／Live 不會因此啟動，恢復交易另用 `migrate-daily`。Agent 可經指令單執行，條件、生效時間與回報方式見 `workspace/decisions/2026-11-12-paper-stage-agent-authority.md` 第一節第 2 項；該項生效之前先問 Owner。帳戶只留著多日策略的部位時（當日那格是空的、永豐部位等於帳本的多日部位、沒有掛單或狀態不明的委託、對帳成功），Owner 在主機執行 `sudo aiql-agent-paper complete-recovery carried` 也能清除 Gate，不必先平倉；不帶 `carried` 的 `complete-recovery`（Agent 指令單只能送這一種）仍要求完全空手，主機也不會自動解（`workspace/plans/2026-11-12-batch1-stop-self-locking.md` 第 2 步；帶著部位的解鎖只有 Owner 能下，見同一份決定第二節）。
- `heal`：watchdog 每五分鐘執行。Paper container、Host Broker 或 socket 不健康時重啟 Host Broker 與同一 exact image 的 Paper container；先以非阻塞方式取得 tick 鎖，tick 進行中延到下一輪；Recovery Gate 存在或 Runtime 已留下 `<db>.chain-invalid.json` 時不重啟容器。
- `stop <paper|live|development>`、`start <paper|development>`：停止 Paper 要先安全暫停、閒置、沒有 Gate，且取得 tick 鎖；停止 Live skeleton 什麼都不等。Owner 的 `stop paper` 會在 `/var/lib/aiql-host/paper.stopped-by-owner` 記下被停的那個容器 ID 與它停止的時刻（從未啟動的容器記 docker 的零時刻）。只有同一個容器仍停在那個時刻、而且沒有 Recovery Gate 時，watchdog 與 `heal` 才不重啟它，watchdog 也不把它當成不健康告警；Paper 之後又跑過（safe-close、手動啟動）、被其他原因再停一次、或被重建，紀錄就不再對應，照常 heal 與告警，heal 重啟 Paper 後移除這筆舊紀錄；docker 無法確認時 `heal` 不動作、watchdog 告警。`status` 的 `paper_stopped_by_owner` 是 `absent`、`honoured`（生效中）、`gated`（紀錄對應但 Recovery Gate 存在，watchdog 告警）、`stale`（紀錄指的是之前的容器或那次停止）或 `unknown`。`start paper`、重建 Paper 的發布或 safe-close 重啟 Paper 時清掉這筆紀錄。Live 不能用 `start` 啟動。

### 交易日與策略

- `select-strategy <base64url 請求>`：讓某交易日整天 cash（不交易）。請求是 `{"strategy_id":"cash","strategy_version":"","trial_date":<該交易日>,"selection_mode":"manual"}`；`trial_date` 是欄位名沿用。縮小到單一策略或交回名單的舊模式已退役，會被拒絕；每個策略都自己判斷。只寫 SQLite，08:15 前生效。
- `prepare-input premarket`：重做 08:15 訊號的資料擷取。
- `rehearse <object_key>`：同 Runtime 的零委託演練。`portfolio-validation-<image 的 64hex>` 驗證資料擷取、隔離模型與接收端；`night-input-YYYY-MM-DD` 驗證夜盤資料與訊號。要求完整 timer set 已暫停、服務閒置、Live 停止、Paper healthy，不自動暫停或恢復 Paper。
- `portfolio-rehearse <base64url 請求>`：Portfolio 的隔離演練。
- `replay-entry <object_key>`：正式 Runtime 已 safe-close、交易 timers 安全暫停、活動 Context 移除且部位為零時，以獨立 Replay Cycle、SQLite 與委託 ID 重跑一份已接受的 Simulation enter 決策，最後確認零部位與對帳。控制物件由 Owner 以 root 放在 `/var/lib/aiql-host/<object_key>`（`object_key` 形如 `paper-controls/replay/<名稱>.json`），執行後只移除同一份未變的檔；成功結果或失敗的 `details` 帶 `control_object_retained: true` 時，讀進來的那份控制物件（不論是否已跑）可能仍在原處（例如磁碟已滿而移不走），Owner 先刪掉它再放下一份，避免同一份再跑一次。

### 工具與資料

- `research-export <base64url 請求>`、`research-import <base64url 請求>`：與研究機交換資料，見「共用研究機」。
- `run-tool <base64url 請求>`：在 Development container 執行一次 Tool（`{"schema_version":1,"tool":…,"arguments":[…]}`），回傳狀態、exit code 與有界的 stdout／stderr；凍結重跑與研究資料在 `/srv/aiql/development/exports`，由 Owner 取回並核對 SHA-256。
- `run-host-tool <base64url 請求>`：Shioaji `market data sync --dataset futures-kbars` 的 TX／TMF 歷史讀取走獨立短期 worker，不占 Paper 控制鎖、不連 Broker socket、不重啟 Broker。這個 worker 自己登入永豐一次（最長 180 秒），不在行情服務 Context 記的連線數裡：有策略 bot 在跑的平日 08:30 到 15:15 不要執行（見「策略 bot」）。其他請求在 Paper 映像內經 Host Broker 執行；Gate 存在時只在 Broker 已服務目前映像時放行，Paper 在跑時不重啟 Broker。
- `install-host-broker <image>`：Host Broker 換成該映像的版本；Paper 指標存在時只接受同一映像，等待 tick 鎖。
- `validate-shioaji <image>`：要求 Paper 暫停且閒置，以模擬帳戶驗證 Shioaji 後恢復原 Broker；結果只回報可用或不可用。
- `install`：依已安裝的 Plan 重新產生交易單元。
- `stage-live`：以健康 Paper 的同一映像重建停止的 Live skeleton。它不啟動 Live；Live 的任何啟用都是 Owner 另外的決定。Live 一旦曾有程序（watchdog 或重建時 docker 回報它啟動過，或重建要移除的 Live 旁有自己的資料庫），主機記在 `/var/lib/aiql-host/live.ran`（watchdog 第一次發現時告警，告警行的 `live_ran_detected=true`，即使 Live 已經停止；`live_ran_recorded` 說紀錄是否寫成，寫不進去時之後每次都再告警）；之後沒有 Live 資料庫的重建一律回 `live_skeleton_ran`，由 Owner 判斷 Live 證據後處理，程式不會移除這筆紀錄。watchdog 停掉從未啟動、卻不在停止狀態（例如移除中）的 skeleton 時只告警不記。docker 列得出 Live 卻查不到狀態時，`stage-live` 回 `paper_live_state_unknown` 且不移除它，watchdog 送出停止並告警。

## 日常 Experimental Paper

日常 Portfolio 只由一個每分鐘的 `aiql-portfolio-paper-tick.timer` 喚醒 Go Planner；日曆、交易日、允許動作與期限由同一版本化 Plan 決定。08:15 訊號在獨立服務 `aiql-agent-paper-signal` 執行，最多兩次嘗試後才用明示原因的 fallback，不占風控或安全鎖；盤中沒有其他決策步驟（11:00 盤中決策已退役，`workspace/decisions/2026-10-29-remove-intraday-and-regime-shadow.md`）。進場只能由原定分鐘啟動，晚到的喚醒不補進場。每分鐘風控、日盤 13:43／13:44 減倉與夜盤收尾依既有 Program 執行；失敗安全服務獨立降低風險，安全終態不明時保留 Context、pending 與 Gate。

每日盤前由 Runtime 自己判斷（`--proposal-mode runtime`）：先依 `rules/market-regime/tmf-daily-3.0.0.yaml` 用前一個完整 TX 日盤算出確定性的 Regime 與波動（固定規則就是權威；接收端在接受前用同一份規則重算一次核對），再讓名單上每個 eligible 策略各自算凍結訊號，得到 `intents`（多／空／不做，每個策略各 1 口，各自記帳停損，帳戶只持淨部位）。淨額方向上第一個策略作為代表策略，由既有 Decision 接收端重算其訊號；淨額為零（全部不做或多空互抵）就是 cash，所有 intents 仍記進已接受的 proposal 與每策略帳本；cash 的 proposal 同樣附上算出的 Regime，因為 E1、T1、B1、D1 的進場規則從已接受的盤前決策讀 Regime（2026-11-11 前的版本 cash 不附，這幾個策略在全部空手的日子一律 `regime_unavailable`）。Owner 的 `select-strategy` 只能讓當日 cash。Regime 資料缺漏、過期、衝突時一律 cash（`regime_unavailable`）；盤中不得換策略。已接受的 enter 被 Risk 拒絕時，原選擇保留，另以 `paper.portfolio_risk_rejected` 事件記錄固定理由。

日盤進場分鐘（08:47）的 multi-day lane 是一個迴圈，不認策略名：Host 先向 Runtime 要 `paper-portfolio multi-day-strategies`（活動 Program 裡 lane 為 multi_day 的策略，依名單順序），再對每個策略問 `strategy-ready --strategy-id <id>`。Runtime 從該策略的 Context 讀 `entry`（`month_end_generator` 或 `signal_runtime`）、凍結的 Signal Runtime 設定檔與 `generator` 規則（到期規則 `window_after_holding`／`clip_holding`、持有天數、`flat_reason`、`contract_check`），自己推導當日是否月底、前月合約與到期、同策略是否已持倉、lane 是否已滿、盤前 Regime；`month_end_generator` 答 `signal` 就是整個進場，`signal_runtime` 答 `ready` 後 Host 才用答案裡的設定檔跑 backtest Signal Runtime 的凍結規則。做多就發布 `portfolio-signals/<日期>-<strategy_id>.json` 並走同一條 tracked open，Runtime 在碰 Broker 前再推導一次方向、合約與持有天數。每個策略的失敗都只是它自己的現金日（step 帶 `strategy_id`，control 事件 stage `strategy.<id>.signal`，判斷紀錄寫原因）；名單本身拿不到或不可信時整個 lane 一筆 `multi_day_strategies_failed`／`multi_day_strategies_invalid`，日盤 lane 照常進場。加一個 multi-day 策略只改 `rules/paper-roster.yaml` 與准入檔，不改 Go。

決策容器使用與 Paper 相同的 exact image，但不掛 Broker socket、Shioaji／FinMind 秘密或 SQLite，一律沒有網路（`--network none`），也不取得任何 API key。單日 Trial 與 Codex 已退役（`workspace/decisions/2026-10-29-retire-single-day-trial-and-codex.md`）；要試新策略就加入每日名單。

所有交易服務以 ExecStopPost 派出終態收集器；收集器驗證原 InvocationID、systemd Result 與實際退出碼，觀察結果進 journal，服務自己的事件已在 SQLite。CLI、Dashboard 與告警共用 session 觀察模型；缺少 Host 終態或實際委託、成交、歸零證據時，不能回報完整週期完成。

每日 EOD 或 failure-safety 在歸零與對帳成功後，才以最長 30 秒的唯讀 `trade-report` 追加當日 Simulation 成交、費稅與損益；報告失敗不改變已完成的安全結果。

## LINE 通知

依 `workspace/decisions/2026-11-13-line-notification.md`，主機把重要的事推到 Owner 的 LINE（和台股網格共用同一個官方帳號，每則開頭是「【台指期】」）。只發不收：聊天室裡打字，台指期不會回。

- **三種訊息。** 出事當下一則（安全鎖鎖上或解開、提早收盤、換版失敗、盤前判斷失敗或改用備援、盤中檢查失敗、安全收盤沒有完成、主機健康檢查沒過與恢復；同一次檢查看到的合成一則）。每個交易日 08:35 一則「今天能不能交易」（盤前判斷還沒有結果時等到 08:45；裡面的「主機檢查正常」代表 `aiql-watchdog.timer` 開著、開機後跑完過、最後一次是成功；最後一次失敗寫「主機健康檢查沒過」，排程停著或還沒跑過寫「主機健康檢查讀不到結果」）。收盤後 14:35 起一則當日報告（平倉筆數與淨損益、新進場與留倉口數、當天的警示、安全鎖與排程；帳還沒結出來時最晚 15:05 發，換版進行中最晚 16:00 發）。休市日不發例行兩則。
- **上限。** 同一種告警一天只即時發一次；一天最多 20 則；當月已發 60 則就停例行兩則，80 則就全停（兩個數字是暫定，等 Owner 看過 LINE 後台再定）。超過 6 小時沒發出去的告警不再即時發，收盤報告會列當天全部的警示。
- **發不出去時。** 主機連不上 LINE（`line_unreachable`）：不算次數，每分鐘再試到連得上。LINE 明確拒絕（`line_unauthorized`、`line_limit_reached`、`line_request_rejected`、`line_unexpected_status`）：下一分鐘再試，3 次後放棄。送出去了但不知道 LINE 收到沒有（`line_no_answer`、`line_server_error`）：當成已發並計入則數一次，用同一個重送鍵再試，3 次後放棄。檢查在送出途中被中斷（主機重開、程式被停）時，下一次檢查也把那一則當成不知道 LINE 收到沒有。放棄的訊息不補發，上鎖通知也一樣；08:35 那一則與收盤報告仍會寫安全鎖鎖著。
- **怎麼跑。** `aiql-line-notify.timer` 每分鐘第 40 秒執行 `aiql-agent-paper line-notify run`，一次最多 50 秒。它每次讀兩個 LINE 檔、告警檔、安全鎖檔、紀錄鏈無效與換版進行中的標記檔、watchdog 與交易排程的 systemd 狀態、Dashboard 唯讀資料與 Runtime 行事曆；不呼叫券商、不拿交易鎖，只寫自己的狀態檔 `/var/lib/aiql-host/line-notify/state.json` 與鎖檔 `/var/lib/aiql-host/line-notify.lock`。它不屬於交易 timer set，暫停或恢復 Paper 不會動它。發不出去不影響交易；`journalctl -u aiql-line-notify.service` 看每次檢查的結果（只有計數與失敗類別，沒有訊息內文）。
- **Owner 設定一次。** 在主機把網格 bot 的 channel token 與自己的 LINE 使用者 ID 各存成一個檔。第一行出現 `token:` 時貼上 channel token 再按 Enter，第二行出現 `user id:` 時貼上使用者 ID 再按 Enter；畫面不會顯示貼上的內容，值也不會留在指令紀錄裡：

  ```bash
  sudo bash -c 'read -rsp "token: " v; echo; umask 277; printf "%s\n" "$v" > /etc/aiql/secrets/LINE_CHANNEL_TOKEN'
  sudo bash -c 'read -rsp "user id: " v; echo; umask 277; printf "%s\n" "$v" > /etc/aiql/secrets/LINE_OWNER_ID'
  sudo aiql-agent-paper line-notify test
  ```

  第三行回 `"sent":1` 而且 LINE 收到「【台指期】測試訊息」就完成；之後一分鐘內會再收到一則「LINE 通知接上了」。回 `"status":"not_configured"` 時看 `files` 哪一個不是 `present`；回 `"send_error":"line_unauthorized"` 是 token 不對，`line_request_rejected` 多半是使用者 ID 不對，`line_unreachable` 是主機連不上 LINE。不要在 LINE 後台按「重新發行」token，那會讓網格的通知失效。
- **timer 什麼時候打開。** 單獨安裝有變更的 Host 控制包（`install-control`）時，安裝提交後打開。成對升級（`upgrade-paired`）要整個升級正常完成才打開；失敗回滾不打開，由清理或復原路徑收尾的升級（`paper_commit_cleanup_completed`、`upgrade-paired-recover`）也不打開，因為那兩條路徑不改任何排程。沒被打開時由 Owner 執行 `sudo systemctl enable --now aiql-line-notify.timer`，或等下一次安裝有變更的控制包。打開失敗不影響安裝結果，`status` 的單元列表看得到它的狀態。
- **停發。** 刪掉 `/etc/aiql/secrets/LINE_CHANNEL_TOKEN`，一分鐘內生效，網格不受影響。要連檢查都關掉用 `sudo systemctl disable --now aiql-line-notify.timer`；下次安裝有變更的 Host 控制包或成對升級正常完成時會再打開它，所以長期停發請用刪檔。退回沒有這個功能的舊控制包時，舊安裝程式不認得這個 timer，它會留在主機上每分鐘失敗一次（只在它自己的 journal），這時也執行這一行 `disable`。
- **Agent 看得到什麼。** `status` 的 `line_notify`：上一次檢查時兩個檔是不是都能用（`configured`，只有是或否）、上次檢查時間、當日與當月已發則數、最後一次發送失敗的類別。Agent 不讀兩個 LINE 檔，也不經指令單執行 `line-notify`。

## Recovery

- 已知發布失敗由同一次 Go transaction 安全回復；未知 mutation 先保留 Gate 與 pending，由固定恢復入口證明原執行已終止，不自動覆蓋。
- Recovery Gate 只阻止 Paper 啟動、timers 與新風險，不阻止修復程式安裝。Gate 存在時 watchdog 不重啟 Paper，先以 `recovery-status` 驗證零部位（或只留著與帳本相符的多日部位，這種情況只有 Owner 能解）、完成 Broker Reconcile，最後才 `complete-recovery`。
- 當日暫停修復用 `migrate-daily <release-id>/paused-repair-YYYY-MM-DD`；夜盤資料或 Signal 接線的修復用 `<release-id>/paused-night-repair-YYYY-MM-DD`。重開排程的動作進指令單之前，空手解鎖後要重開現行那一版的排程，是在 Owner 同意之後用 `paused-repair-<當日>` 做（`workspace/decisions/2026-11-12-paper-stage-agent-authority.md` 第一節第 2 項）；這兩種切換的其他用途也要 Owner 明確批准。`paused-repair` 與 `paused-validation` 的日期必須是當日台北日期；`paused-night-repair` 的日期是夜盤輸入的交易日（通常是上一個完成的交易日，最多 7 天前）。切換前所有 Paper timers 已 disabled／inactive、服務閒置、Paper healthy、Live stopped。它們不補送錯過的進場，也不改變 Risk 或策略權限。
- `/run/aiql-secrets` 是 tmpfs，重開機即清空；`aiql-boot-secrets.service` 在 docker 與 Host Broker 之前重建它。沒有它，`--restart unless-stopped` 的 Paper container 起不來，Paper 維持 fail closed 直到 `refresh-secrets`。
- 磁碟備份是 DLM 每日快照，換機與災難回復見「AWS EC2 主機」。從備份回復後 Paper 保持停止，直到 Reconciliation 完成。

## 驗證批次

`python -B scripts/check-paper.py --json` 一次執行 Portfolio 生命週期、SDK／Snapshot worker、Go Host 控制與主機層（映像以本機 image ID 命名、建置與控制路徑不含 registry、Host 控制包可建出 amd64 與 arm64）四組測試；缺測、跳過或沒有測試摘要不算通過。`paper-validation.yml` 可在 GitHub 手動執行同一批次與真 systemd 測試；同 Runtime 的零委託演練是 Owner 在主機上的 `rehearse portfolio-validation-<image hex>`。合成成交、真實唯讀相依與正式交易週期分開回報；整批始終 `full_cycle_completed=false`，不能取代實盤時段觀察或授予 Paper／Live 權限。
