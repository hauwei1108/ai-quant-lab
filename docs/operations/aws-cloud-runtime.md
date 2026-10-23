# AWS Cloud Runtime

AI Quant Lab 以 GitHub 與 AWS 作為正式開發及 Runtime 路徑；互動式開發 Agent 是 Claude Code。本機電腦不是 Runtime；Runtime 發布由明確 dispatch 的 GitHub OIDC workflow 執行，Agent 的雲端開發只使用開發用憑證（`workspace/decisions/2026-10-18-aws-access-and-infrastructure-automation.md`）。

## 架構

- `ap-east-2` 單一 ARM Linux EC2；Paper Container 常駐，Live Container 是預設停止且零權限的獨立骨架，Development Container 按需啟動。
- Shioaji 只在同機 Linux Paper Host Broker Gateway 執行，Paper Container 經 Unix Socket 呼叫；Live Container 不掛載該 Socket 或任何交易 Secret。
- SQLite 與工作資料位於保留的加密 EBS；交換資料使用 S3；映像使用 ECR immutable exact digest。
- EC2 不開 inbound、不設 SSH Key；Runtime Workflow 只以 GitHub OIDC 短期身分呼叫固定 SSM Document。互動式 Agent 的 CloudFormation 開發只使用 DPAPI 保護的開發用憑證 profile `ai-quant-lab-codex-development`，不使用短期 SSO；主 Stack 的高權限變更（含 IAM、刪除與取代）只走 OIDC workflow `infrastructure-change-set.yml`；其他超出開發用憑證邊界的 IAM、Secret、SSM remote control 或高權限變更一律 fail closed。`ai-quant-lab` SSO profile 只供 Owner 自行使用。
- CloudWatch 與 SNS 負責健康監控和告警。Repository 不含秘密、Runtime DB、log 或逐次 Evidence。

## 按需發布

程式推送到 `main` 不會自動發布。建置與部署是兩個獨立的明確操作：

1. `.github/workflows/cloud-runtime.yml` 接受 `component=runtime|dashboard|host-control`，只建置、掃描並回報 ARM64 immutable digest，不呼叫 SSM、不替換任何環境。
2. `.github/workflows/cloud-deploy.yml` 接受既有 `image_digest` 與必要的 `target=development|dashboard|paper`；重新核對該映像的掃描結果，再呼叫固定 SSM Document。缺少目標不得預設成 Paper。
3. Development 更新只處理自己的 container、workspace 與版本指標；與研究、資料同步共用 Development 鎖。Dashboard 使用自己的映像、`dashboard.current` 與原 OAuth／SQLite 唯讀設定。兩者比較操作前後的 Paper image、Context、timers、Broker 程序與 Live 狀態；失敗只恢復自己的目標。
4. Paper 更新先以獨立、無網路／Broker／秘密的候選 container 驗證 Runtime 初始化與健康，再進入原本 Paper 發布鎖、Shioaji 唯讀驗證、exact digest 替換與回復。候選健康檢查不等於完整策略 Trial QA；指定策略的安全驗證仍須依適用分流完成。
5. Go 編排器在已知、可驗證的失敗終態恢復原 exact image／Context；容器操作或 Runtime mutation 終態不明時保留 pending 與 Recovery Gate，不能盲目重送或切回舊版。只有確認原執行程序與容器世代已終止，才由正式恢復入口查證並收尾。Paper 發布不替換 Development。

同一既有 Portfolio Program 的 Runtime 更新使用 `.github/workflows/paper-release.yml` 明確觸發，提供目前 Git SHA、新 Release ID，以及僅在活動 Context 已安全移除時使用的前一候選 Release ID。此入口先執行 Paper Day Check、核對正式 Host control bundle SHA，接著建置並掃描 ARM64 image，以新 digest 呼叫 `paper-daily-prepare`。候選準備不暫停 Paper；成功後才由 `paper-daily-migrate` 在正式維護時窗執行既有零掛單／零部位檢查、切版、同 Runtime 演練、完整 timer set 恢復及失敗回滾。準備完成後無論切版成功或失敗，都再取得一次正式唯讀狀態供核對；未知或矛盾結果先查委託／部位與 Recovery Gate，不盲目重送。Host bundle 不符會在建置前停止；Host 發布仍按下方 change set 流程。Workflow 成功只證明指定 Portfolio Release 已配置，不代表未來正式觸發或交易週期完成。`paper-review-enable` 依其獨立驗證後另外啟用。其他元件與有界修復仍使用各自既有入口。

驗證範圍依實際相依決定：Dashboard 使用獨立 target；純研究變更只部署 Development；若研究變更也修改正式 Signal 共用實作，仍屬交易 Runtime 相依。只修改 Selector 資料時使用既有 `paper-selector-update`，只修改 Host control 時發布該程式包；只有交易 Runtime Source 或其依賴改變才重建對應 image。交易策略、Risk、Broker、Execution、委託或平倉行為改變時，依既有分流執行對應安全與營運驗證。

在準備建置前，可用 `python -B scripts/release-scope.py --base <原始commit>` 列出目前已追蹤變更的 Runtime、Host、Dashboard、Selector、基礎設施與不明範圍；比較兩個已提交版本時另給 `--head <目標commit>`。輸出只供本次直接 Caller／Binding／測試盤點，不觸發建置或發布、不新增准入 Gate；`needs_scope_review` 不代表需要重問已獲批准的 Owner 決定。未追蹤的 Runtime Evidence 不參與分類。

每個 Runtime Container 固定帶入 `AIQL_TRANSACTION_AUTHORITY=false` 與 `AIQL_LIVE_EFFECT=none`。Image 發布不是 Paper／Live、Risk 或 Broker 授權。

計畫性暫停與同任務恢復的規則以 `paper-ops` skill 為準；Host 端由 Go 編排器 `cmd/quant-paper-control` 與 `internal/papercontrol` 執行。若部署、切版或計畫性維護前 Paper 原本已啟用，執行者必須記錄 `paper_was_active=true`。成功或回滾後都要在同一任務內恢復原 Release 的 Context／Program 與完整交易 timer set，並驗證 `enabled`／`active`、Paper healthy、Live stopped；只有真正的 Broker／Risk／委託／部位／歸零／對帳安全終態不明，才保持暫停並先走 Recovery。現行 Portfolio 的完整交易 timer set 只有 `aiql-portfolio-paper-tick.timer`；兩個 Decision 由 tick 非同步喚醒獨立服務。單日 Trial 保留其獨立四個 timers。切換前仍須記錄實際舊 Release 的 timer set，不能用新規格冒充原狀。獨立的 daily-review timer 另記其原狀與啟用結果。

Live 使用獨立的 `.github/workflows/live-runtime-promotion.yml`。它不建置 Image，只能把目前 Paper 使用的 exact digest 建立成停止的 Live Container，並要求 `live-release` Environment、`main` branch policy、原始 actor 與重新執行 actor 都是 Repository Owner，以及固定人工確認字串同時成立。這個骨架沒有 Broker socket、交易 Secret、Live Context、排程或啟動介面。

## 雲端操作

`.github/workflows/cloud-operations.yml` 提供固定選項：

- `status`：回報 Host control bundle SHA、Paper Host Broker、Paper／Live／Development Container、Legacy 與 Portfolio 交易 timer，以及 Decision、Session、Portfolio tick、安全、EOD 與 Review service 的最後結果與進出時間。只有活動 Release 的完整 timer set 全部 `disabled` 加 `inactive` 才視為安全暫停；缺失、混用或讀取失敗回報 `unknown`。

盤前行情診斷以 `agent_paper_market_input_stage` 寫入既有 CloudWatch `agent-paper-operation-log` stream，記錄資料種類、請求起迄日、同步／摘要／資料覆蓋／投影／打包／輸入驗證階段、Tool exit code、白名單錯誤碼及可驗證的 HTTP status。輸入快照使用 cash 時另記其原因與實際收錄檔案數；0 個檔案只表示決策未收錄行情，不代表 Host 資料目錄為空。原始 Tool 回應、stderr、秘密與帳戶資訊不存入診斷。這是 Host 的旁路觀察，沿用 CloudWatch 90 天保留與有界暫存上傳；正式 Decision、Risk、交易與對帳仍以 append-only SQLite 為準。記錄或上傳失敗不改變命令 exit code、cash、安全動作或排程。Host 包更新後 `status` 回報 recorder SHA；實際盤前紀錄僅於正式流程發生後觀察。
- `runtime-complete-recovery`：只在完成 Broker 安全確認且取得 Owner 明確批准後清除 Recovery Gate；Paper／Live 不會因此啟動。
- `logs`
- `sync-data`
- `run-tool`
- `run-host-tool`：Shioaji `market data sync --dataset futures-kbars` 的 TX／TMF 歷史讀取使用獨立短期 worker，寫入 AWS Development 的 Shioaji 資料目錄，不占日盤控制鎖、不連 Broker socket、不安裝或重啟 Broker。完整請求只分類一次；不合法歷史請求直接拒絕。其餘 Host Tool 沿用 Paper 控制鎖，忙碌時立即回報。歷史 worker 綁定目前已安裝的 exact Paper payload，單批日盤最多30個日曆日、夜盤最多29個起始日；該版本尚未支援的能力不得冒稱可用。
- `upload-artifact`
- `agent-paper-recovery-status`：只有在所有 Paper 交易 timers 均為安全暫停時，短暫建立唯讀 Simulation Context，讀取已去識別的部位總數後立即移除 Context 與 Snapshot；不送委託、不清除 Recovery Gate。Portfolio 安全暫停可保留原活動 Context，查核使用完整 96 隨機 bits 的獨立 observation Context，不改寫原 Broker Context；仍要求 Trial timers／服務安全暫停且 Trial Context 不存在。`position_observation` 最多列出兩筆 TMF 代碼、方向、口數、價格與損益的白名單欄位；未知格式回傳 null，不輸出帳戶欄位，也不由這份觀察改變安全判定。
- `paper-portfolio-recover`：Owner 的 main Workflow 接收有界 base64url JSON 請求。固定欄位為 `portfolio_recovery_schema_version=1`、`mode=verify|resume`、現行 `release_id`、`context_sha256`、`program_sha256`、immutable `image_digest`、帶時區的 `issued_at`／`expires_at`，效期最多 10 分鐘。`verify` 在所有交易 timers 已停用時，重新查真實 Simulation 零部位、零活動／未知委託及 canonical SQLite reconcile；可在保留一般 Recovery Gate 下查核，但不建立／清除 Gate 或變更 timers，存在 Gate 時 `safe_for_resume=false`。查核期間 Gate、服務、綁定改變或最後快照過期皆拒絕成功；`resume` 只在同一批准範圍與完整安全證據成立時啟用唯一 Portfolio tick timer。原 Context／Program／Broker Context／image 不得漂移，其他 Paper 排程及 queued service 不得混用，Live 必須停止。不延長原 Context、不补跑錯過的進場、不送新委託。未知安全 Gate 不可移除；`resume` 中斷留下的同綁定、未被安全動作碰觸的恢復意圖，僅可由 `resume` 先停 Portfolio timer 並重做全部安全查核後回收；`verify` 一律保留 Gate。失敗碼走既有去敏 CloudWatch 旁路，不保存原始 stderr；成功 stdout 與 stderr 維持分離。
- `agent-paper-recovery-cleanup-context`：只在所有 Paper 交易 timers 均安全暫停、活動 Runtime Context 已移除，且以既有 Simulation Broker Context 即時確認零部位後，移除該次失敗殘留的 Broker／Market Context；不送委託、不啟用排程、不清除 Recovery Gate，無法證明零部位時保留 Context 並失敗關閉；失敗的 details 帶出快照錯誤碼（`snapshot_error_code`）或部位與委託數量。
- `paper-portfolio-recover mode=verify-no-context|complete-no-context`（一次性，見 `workspace/decisions/2026-10-19-go-paper-no-context-gate-recovery.md`）：只處理 2026-10-19 舊 Bash 主機留下、活動 Context 已不存在的空 Recovery Gate。
  - 請求欄位：`portfolio_recovery_schema_version=1`、`mode`、`release_id`、`program_sha256`、`image_digest`、`issued_at`／`expires_at`，效期最多 10 分鐘。`complete-no-context` 另帶 verify 回報的 `gate` 物件（`mtime_ns`、`size`、`sha256`、`identity`），必須逐字複製，不經浮點數轉換。
  - 兩者都以兩次 Simulation 快照加上該 Program 的 canonical reconcile 查核。`verify-no-context` 不解除 Gate，有部位或委託時回報 `not_flat_gate_retained`。
  - `complete-no-context` 只在 Owner 看過 verify 結果並明確批准後送出，且須先以 cleanup-context 移除舊 Broker／Market Context。成功為 `recovery_completed_paused_no_context`，timers 保持停用。
  - 使用後在下一個 Host bundle 刪除這兩個模式。
- `paper-portfolio-recover` 的 `mode=repair` 用於 Owner 批准的已成交日盤委託修復。在原有短期、精確來源綁定欄位外，必須提供 `target_release_id`、`target_image_digest` 與當日精確 `client_order_id`（`agent-paper-YYYYMMDD-day-entry`）。目標須先經既有建置／掃描與 `paper-daily-prepare`；Host 比對 hash-bound Context、Program、策略、roster、selector、期限及權限，只容許相同範圍的映像與 Release 更換。所有交易 timers 停用、Live 停止且既有 Safety Gate 保留，才可成對更新；原單須有 canonical pending intent、相同原始授權及券商已成交對帳。新 Runtime 沿用既有無委託 control rehearsal／准入，再以原 `close-day --close-reason safety_flatten` 確認成交、平倉及對帳，絕不呼叫新進場或啟用交易 timers。暫存 repair marker 釘住原委託身份與版本；中斷後只接受同一來源／目標的短期請求，涵蓋原 pending-entry、原持倉、原 pending-close 及已歸零。未知 release terminal 不盲目重送；安全操作後失敗保留新版本與 Gate，不能回滾丟失原委託狀態。成功為 `portfolio_repaired_paused`，仍保留 Gate；後續恢復另循既有 verify／Owner Gate 清除／resume。
- `paper-portfolio-recover mode=recover-repair` 只續接同一持久 repair intent，沿原來源／目標與 exact client_order_id，重新提供最多十分鐘的請求效期。先證明原 Host 程序及容器執行已終止，再查實際 Release／Context／原單與授權。已證明 target pair 生效時只續原單歸零／對帳；未生效時只有原 ledger、授權、canary 與綁定均未變才可安全回復。不能證明時保持 Gate／pending 並明示 blocked，不補送 create／admit／activate／entry；恢復成功也維持 paused。
- `agent-paper-recovery-order`：只有在所有 Paper 交易 timers 均為安全暫停時，確認一筆精確 `agent-paper-replay-*` 模擬委託的外部狀態；仍掛單時只取消該單，已成交時回報失敗並改走既有安全平倉，不得送出新風險或清除 Recovery Gate。
- `agent-paper-safe-close`：先擋新風險並暫停 Paper／Trial 排程，透過既有 Risk／Broker 出口取消及歸零 Portfolio 的 Day 與 MultiDay lane，再核對 canonical reconcile 與真實 Snapshot 零部位／零活動／零未知委託。只有原 producer 已終止、沒有 pending、綁定與檔案身分未變，才退休自己的活動 Context；foreign Gate、未知結果及部分成功都保留 Context／Gate 並回報失敗，不能把日盤收尾冒充完整歸零。
- `agent-paper-timeline`：`relative_path=YYYY-MM-DD` 讀取第一頁去敏時間線；依 `next_offset` 使用 `YYYY-MM-DD/OFFSET` 續讀，直到其為 null。`event_count` 是完整事件數，不能以單頁冒充整日。單筆事件超過12KB時保留事件身分、階段與結果，details明示 `omitted_due_to_size` 及完整事件的canonical JSON雜湊／大小；原文保留SQLite，不阻斷後續事件，也不能稱該筆細節已完整讀取。`YYYY-MM-DD/report` 透過目前有效的 Paper Context 讀取券商該日 Simulation 已實現損益，將去識別結果追加至 SQLite，並回傳價格、費稅、已知損益與資料缺口。這些查詢不送單、不變更交易狀態或排程。
- `agent-paper-timeline relative_path=YYYY-MM-DD/signal` 以 SQLite `mode=ro` 讀取已接受盤前決策的原始訊號與未進場原因，不重算 Signal、不呼叫 Broker、不改寫證據。新紀錄的 `binding=canonical_journal` 驗證保存的原始 artifact SHA；舊紀錄若只找到同策略／日期／Regime、input 建立至 acceptance 完成之間的唯一檔案，標記 `legacy_identity_and_time_only` 與 `canonical_signal_binding=false`。找不到、衝突或雜湊不符皆明示，不能把缺少原因解讀為正常策略 cash。
- 夜盤 Host 資料或訊號失敗時，先把階段、交易日、白名單錯誤碼、回應類型、工具退出碼及有界 K 棒覆蓋摘要寫入短暫的去敏佇列；獨立 uploader 以固定事件 ID 寫入 Go Runtime 的 append-only `operation-log.sqlite3`，成功確認後才移除佇列項目。用 `agent-paper-timeline` 查對應夜盤交易日；原始工具訊息、stderr 與秘密不進入 SQLite。CloudWatch 保留去敏診斷作為 90 天輔助觀察，SQLite 紀錄不設自動刪除或歸檔。紀錄故障不得阻擋既有拒絕進場、對帳與安全收尾。
- `agent-paper-replay-entry`：在正式 Runtime 已 safe-close、所有 Paper 交易 timers 安全暫停、活動 Context 移除且正式部位為零時，以 S3 短期控制物件提供一份已接受的 Simulation enter 決策，使用獨立 Replay Cycle／SQLite／委託 ID 重跑進場 seam，最後強制確認零部位與對帳；不依賴固定時鐘，不得取得 Live 權限或寫入正式 Paper Evidence。
- aiql-agent-paper verify-trial-candidate <request.json>（Owner 在 Paper 主機執行）：接收 `ops paper-trial prepare` 的 trial_prepare 控制物件，在 /srv/aiql/candidates/<release>/<nonce> 以候選 exact image、私有 SQLite 與凍結配置執行完整六情境。Paper 保持原版本／Context／timers／Broker，候選只有無網路、無秘密與無 Broker 的資料掛載；主機於程序結束後把實測 image、隔離與 Paper 保護狀態寫進 observation.json，並寫下 SHA 綁定的 verification.json。
- aiql-agent-paper finalize-trial-candidate <release>/<nonce> <verification_sha256> <qa-owner>：以同一候選 image 隔離執行 qa-finalize，receipt 的 `local_verification` 只接受這份主機紀錄，產生獨立 QA Decision。輸入唯讀，候選結果輸出與主機收據分開；同 receipt 可重試，不啟用 Paper 或 Canary。
- paper-strategy-switch：以 manual／ai 和日期記錄每日選擇來源；manual 指定 strategy=id@version。只寫 SQLite，不走部署或停用排程。
- paper-daily-prepare／paper-daily-migrate：一次平台升級先以候選映像唯讀檢查 canonical Paper 觀察，再整合發布、同 Runtime 演練及原 Paper 恢復。沒有合格名單時在暫停前拒絕。
- paper-trial-install：既有首次單日候選的安裝入口。新候選能否納入日常名單依 `rules/experimental-paper-fast-path.md`，不以先有 Paper 成交作為前提。
- paper-selector-update：在盤後／盤前資料捕捉前更新獨立 Selector 資料。交易 Runtime 與決策容器共用唯讀目錄，保持 Broker／Risk／SQLite 與秘密隔離。
- Trial 實際啟用前要求每日 Paper 安全暫停、同 Release Canary、同 Runtime 控制演練及無未知委託／部位。可在前一日 14:00 後或當日 08:15 前預備啟用；日期窗口前的排程補跑不讀資料、不呼叫模型或 Broker。13:43 主歸零、13:44 獨立備援，一天結束或安全失敗後停用 Trial timers 並移除 Context。初次 Canary 不代表已實跑完整交易日，Live 保持關閉。

Workflow 只能呼叫 `CloudOperationsDocument` 的白名單分支，不能傳任意 Shell。Tool request 仍由 Go Tool 邊界與活動 Context 驗證；Broker Tool 仍是唯一券商出口。

## 日常 Experimental Paper

資料修復的盤前演練會在新 input capture 前執行與正式盤前相同的 sync／projection；
共用 Regime 資料不可用或打包／capture 失敗會使該演練失敗，合法策略 cash 仍可通過。
日常名單的專用來源失敗只停用依賴該來源的候選；其他來源繼續同步。
Input schema 3 的可選 `failed_market_roots` 綁入原 input SHA；可用與失敗 roots
必須精確分割 frozen Context 的依賴集合。候選 `eligible/reason` 由 Runtime 檢查，
TX 共用根失敗仍全局 cash，選到失敗候選或偽造資格仍拒絕。
`paper-day capture-input --failed-market-roots <逗號分隔的精確root>` 只接受日常盤前；
盤中從同日 canonical accepted input／decision bytes 核對 SHA 後繼承限制。
`paper-day market-roots --input-snapshot <path>` 回傳經驗證的 `available_market_roots`；
盤中打包用 `--environment paper --db <canonical DB> --phase intraday --decision <premarket>`
取得已接受的盤前範圍，不將舊 input 的時間當作新授權。失敗來源的磁碟殘留資料不打包，
在 worker 與隔離 receiver 中以唯讀空目錄遮蔽。正常演練回執包含可用候選、
資料失敗候選及失敗 roots 的數量，這些數量不授予交易權限。
Intraday 與歷史 accepted-input replay 不重新同步，避免破壞既有資料指紋。
夜盤當日演練使用 current 取數與正式相同的快取規則，較早日期才用 historical-rehearsal；
兩者的診斷皆保留 replay 身分，不建立正式交易事故、訊號或委託。
夜盤失敗的固定取數階段與例外類型會經 Host 去敏後寫入既有 append-only SQLite。
部署時先更新支援新欄位的 Runtime，再更新 Host；回滾需配對恢復 Host／image，
無法接收的診斷保留在原佇列。舊 image 會拒絕含新欄位的 input；不得刪欄位、改 hash
或覆寫已接受決策以恢復交易，須驗證當日格式相容與既有安全回復路徑。
演練回報實際 signal date 與 evidence mode，不以當日演練替代隔日截止資料及正式排程結果。

日常 Portfolio 的設定準備與切換由 Go `prepare-daily`／`migrate-daily` 承接，正式入口為 `paper-daily-prepare`／`paper-daily-migrate`。固定 Canary 的舊 S3 activate／prepare-release／單階段 input-rehearsal wrapper 已退休；底層已批准 Entry、Context、Risk 與 Runtime control rehearsal 契約保留。恢復不得延長原 Context 期限或增加策略權限。

有界安全修復依 `rules/experimental-paper-fast-path.md` 完成受影響回歸與獨立檢視。資料／決策接線使用 `agent-paper-rehearse object_key=portfolio-validation-<exact image SHA256>` 驗證真資料擷取、隔離模型及接收端。盤前與盤中共用私有 accepted-input SQLite，不發布正式 inbox、不建立交易 Cycle。fallback 明示模型未觀察。這是同 Runtime 的零委託驗證，不能冒充正式交易週期。

Paper 批次驗證入口為 `python -B scripts/check-paper.py --json`。Linux／CI 一次執行 Portfolio 生命週期、SDK／Snapshot worker、純資料／演練 Adapter 及 Go Host 控制四組測試；每組失敗仍繼續後續組別，缺測、跳過或沒有測試摘要不算通過。Portfolio 使用壓縮時鐘、合成 SDK 及獨立暫存 SQLite，實際呼叫 Portfolio、Risk、Broker CLI、Snapshot、委託接收與成交對帳程式，涵蓋 cash、多空、查詢逾時、成交回覆遺失後重啟、過期／未知部位、停損、正常平倉失敗後補救及隔日準備。Host 另外檢查日夜盤與跨午夜時間分派。Windows 可跑生命週期；Linux 專用組別標記 `not_run`，整批不宣稱通過。

Runtime 建置在 exact image 內，以無網路、唯讀根目錄及無正式掛載的 container 執行同一份 compiled lifecycle batch，未通過不得回報 verified image。`paper-validation.yml` 可手動執行離線批次；只有明確選擇 `run_aws=true` 並給定正式 image 的 `sha256:<64hex>` 時，才沿用 `cloud-operations.yml action=agent-paper-rehearse object_key=portfolio-validation-<64hex>`。此入口要求完整 Paper timer／service set 原已暫停、Live stopped、Paper healthy，並核對 container image、Host Broker 指標及實際 Broker PID 的 release 目錄。它不自動暫停或恢復 Paper，也不部署。

AWS 批次依序收集隔離 native lifecycle、唯讀真實 Broker Snapshot、盤前／盤中輸入演練與前後版本／Context 一致性；獨立群組繼續執行，盤前失敗時相依的盤中標記 `not_run`。資料與選擇接收沿用既有隔離演練；盤前經實際 Handoff 接收後，將 Decision／input bytes、選擇來源及候選引用的資格觀察寫入私有 SQLite，供盤中沿用正式 capture／receiver。私有庫沒有 Release、Cycle 或排程權限，不發布正式決策。Snapshot 及 QA 輸出使用隨機私有路徑，結束移除。模型使用 fallback 時明示 `model_service=unavailable_fallback_used`。合成成交、真實唯讀相依及正式交易週期分開回報；整批始終 `full_cycle_completed=false`，不能取代實盤時段觀察或授予 Paper／Live 權限。

固定單一策略且有界的日常 Experimental Paper 依 `rules/experimental-paper-entry.md`：固定精確 Image、活動 Context、唯一策略與硬上限，執行核心安全測試及同 Runtime 無委託 rehearsal。它不需要 Frozen QA Plan 或獨立 Operational QA，也不宣稱 `operational_ready`。

日常 Portfolio 只由一個非 Persistent 的每分鐘 timer 喚醒 Go Planner；日曆、交易日、允許動作與期限由同一版本化 Plan 決定。盤前／盤中模型在獨立服務執行，最多兩次模型嘗試後才使用明示原因的 fallback；不能占用風控或安全鎖。進場只能由原定分鐘啟動，已開始的輸入作業最多使用原有十分鐘 tick budget；晚到喚醒不得補進場。每分鐘風控、日盤 13:43／13:44 減倉及夜盤收尾沿既有 Program 執行，日盤收尾保留 Program 合法跨日持倉。失敗安全服務獨立降低風險；安全終態未知時保留 Context、pending 與 Gate，不以刪掉 Context 掩蓋未完成工作。

日盤的收尾喚醒覆蓋 13:45 至 14:59，夜盤覆蓋 04:55 至 04:59；只允許既定窗口內的收尾，不能補送進場。夜盤重複收尾若只增加同 binding／cycle 的已確認 flat reconciliation，保留第一筆關閉證據的 hash、revision 與時間；不同 Program、已失效來源或中間有交易狀態改變仍拒絕，不能覆寫歷史。

已接受的 enter 被 Risk 拒絕時，原 Agent 選擇保留；獨立 `paper.portfolio_risk_rejected` event 追加至 canonical SQLite，保存固定理由及精確 Program／策略／Session 綁定。CLI、Dashboard 與共用觀察顯示具體風控原因，不改成策略 cash；已成交後的重複拒絕不覆蓋原成交。缺失的舊 Risk 證據保持 UNKNOWN。Broker 與帳本以 gross 口數比對，多空方向不做抵銷。Dashboard 沒有即時 Host 快照時仍保留 `fresh_host_snapshot`，不能宣稱當前服務／帳戶已驗證或完整交易週期通過。

所有交易服務以唯一 ExecStopPost 完成模型清理並派出終態收集器。收集器驗證原 InvocationID、systemd Result 與實際退出碼後才寫去敏 Operation Log；通知／日誌不可改寫交易結果。通知 SQLite receipt 只有 SNS 發送成功後才 mark。CLI、Dashboard 與告警共用 session 觀察模型，區分正常 cash、資料不足、工具失敗及未觀察；缺少 Host 終態或實際委託／成交／歸零證據時，不能回報完整週期完成。

正常平倉單若已由券商外部驗證為 `cancelled`、但 Simulation 部位仍存在，獨立安全流程最多可使用同週期唯一的 `recovery-exit` 冪等鍵再次送出一口平倉。原單仍是 submitted、已成交或狀態不明時不得建立補救單；補救單也不得再次衍生另一個委託 ID。

每日 EOD 或 failure-safety 只有在歸零與對帳已成功、`execution_cleanup_ready=true` 後，才以最長 30 秒的唯讀 `trade-report` 查詢該交易日 Simulation 成交、費稅與損益並追加至 canonical SQLite。報告失敗或逾時不改變已完成的安全結果、不阻止 Context／暫存清理、不重送委託，也不改變隔日排程；Dashboard 對缺失報告維持 `UNKNOWN`。

`aiql-daily-review.timer` 預定台北時間平日 07:45 獨立執行 Portfolio 研究覆盤。命令讀取前一交易日日盤、當次跨午夜夜盤及跨日部位的 append-only SQLite 證據；持有中的退出結果標為 `not_observed`，缺少來源或 Paper 已安全停用時產生 partial 覆盤。夜盤訊號與 session 完成觀察不參與交易授權；已知錯誤來源只能追加失效紀錄並重算受影響覆盤。Host 安裝器維持 review timer 原有狀態，正式發布與獨立 QA 完成前不自動啟用。已安全完成的交易終態與活動 Portfolio timer set 不受覆盤或通知影響。

手動 `paper-portfolio invalidate-review-source` 會返回原覆盤及後續最多四份覆盤的修訂 ID、缺證與 `notification_due`；執行者須檢查並向 Owner 回報這份輸出。這項手動更正不自行寄送 SNS；例行 07:45 覆盤的缺證與重複疑點仍由 Host 的既有 SNS 通知處理。沒有活動選擇、夜盤觀察、時窗內 ledger 變動或持倉的安全停用日會略過，不每天製造缺證告警。

正式 Portfolio Program 與新 Runtime exact digest 一起切換成功後，`paper-review-enable` 才能啟用獨立 review timer。Host 在啟用前核對指定 Release、活動 Program、Paper health、無待處理委託與 Live stopped；失敗保持 timer 關閉。這個固定 SSM 動作只啟用覆盤，不變更交易 timers 或交易權限。Go 控制器由 `internal/papercontrol/review_enable.go` 的 `ReviewEnable()` 執行 `review-enable`；前置條件不符或有 Recovery Gate、待處理 Runtime 命令及其他 Host 操作時拒絕，review timer 保持關閉。
計畫性 `paper-daily-migrate` 與原本在跑的成對 Upgrade 在替換映像前暫停 review timer；成功後不自動恢復，只能由 `paper-review-enable` 明確恢復（`internal/papercontrol/migration.go`、`deployment_upgrade.go`）。`KeepPaused` 成功與已知失敗的回滾，會恢復原 review timer 的 `enabled`／`active` 或 `disabled`／`inactive` 狀態。一般安全停用仍保留 review timer，讓次晨可產生缺證覆盤。
每日盤前 Selector 依 `tmf-daily-2.1.0`，只用前一完整 TX 日盤建立 TMF 的 Bull／Bear／Sideway 與 Low／Normal／High 狀態，再於原有 frozen roster 與各策略硬 Gate 內選一個策略或 cash。TX 資料缺漏、過期、衝突、不是精確前一交易日或沒有策略符合時一律 cash；盤中不得換策略，Risk、Broker、成本、停損與 Live 邊界不變。

盤前選擇被正式接受後，獨立且可重試的 one-shot worker 以同一 `tmf-daily-2.1.0` 做 deterministic audit。Worker 先以已接受 proposal 的原始 bytes 綁定 canonical Runtime SQLite，再把 `market.regime-shadow` 鏡像至 Operation Log；重試只重用同一 canonical Evidence。原接受命令不等待 audit；沒有新增 timer 或排程。Audit 的 `observed`／`not_observed` 都不修改已接受決策、策略資格、Risk、Broker、委託、部位、歸零、對帳或 Live。

Codex decision container 使用與 Paper 相同的 exact image，但不掛 Broker socket、Shioaji／FinMind secrets、SQLite 或 AWS credentials。專用 `OPENAI_API_KEY` 只在啟動時從 Secrets Manager 經 stdin 交給同版本官方 Responses proxy companion；Codex container 只和 proxy 共用當次 network namespace，本身拿不到 key。Codex 子程序環境排除所有秘密，兩個 container 結束即移除。EC2 Metadata hop limit 固定為 1。詳細 container 與去敏 Operation Log 送 CloudWatch 並保留 90 天；決策與交易重要 Evidence 仍以 append-only SQLite 為準。Operation Log 使用獨立 SQLite 與無錯誤回傳的旁路 Interface，寫入或 CloudWatch 傳送失敗不得改變 Agent、Risk、Broker、Execution、取消、停損、歸零或對帳結果。

固定單一策略與 `rules/experimental-paper-fast-path.md` 限定的 TMF 日盤策略名單，依五條安全線、受影響核心測試及同 Runtime 無委託演練進場。增加商品／Session、提高硬上限、盤中或無界選策略、實質改變 Risk／Broker／Execution 行為、Qualification 與 Live，仍走受影響範圍的完整 Operational Release 與獨立 QA。Portfolio 夜盤與跨日能力只依其已批准 Program 及實際 Exposure 驗證，不由日盤快速通道擴權。

## GitHub Environment variables

第一次 CloudFormation 更新後設定：

- `runtime-release`: `AWS_DEPLOY_ROLE_ARN`、`AWS_REGION`、`AWS_ECR_REPOSITORY_URI`、`AWS_INSTANCE_ID`、`AWS_RELEASE_DOCUMENT_NAME`
- `live-release`: `AWS_LIVE_PROMOTION_ROLE_ARN`、`AWS_REGION`、`AWS_INSTANCE_ID`、`AWS_LIVE_PROMOTION_DOCUMENT_NAME`；Environment 只允許 `main`，Workflow 只接受 Repository Owner 與固定確認字串。
- `cloud-operations`: `AWS_OPERATIONS_ROLE_ARN`、`AWS_REGION`、`AWS_INSTANCE_ID`、`AWS_OPERATIONS_DOCUMENT_NAME`
不得設定 `AWS_ACCESS_KEY_ID` 或 `AWS_SECRET_ACCESS_KEY`。

## 按需基礎設施變更

需要修改 `deploy/aws/template.yaml` 時，Agent 只使用開發用憑證 profile `ai-quant-lab-codex-development`，不使用短期 SSO。主 Stack 的 change set 一律走 `infrastructure-change-set.yml`（見下方「主 Stack change set workflow」）；開發用憑證只能讀主 Stack，其他超出開發用憑證權限的變更沒有可用路徑，一律 fail closed（`workspace/decisions/2026-10-19-infrastructure-change-set.md`、`workspace/decisions/2026-10-18-aws-access-and-infrastructure-automation.md`）。唯一例外是首次 Go 接管的成對 change set，由 Owner 在 AWS Console 執行（`workspace/decisions/2026-10-19-go-paper-takeover.md` 決定 1，見文末「首次 Go 接管」段落）：

1. 以開發用憑證唯讀確認主 Stack 狀態，必要時 `validate-template`；template 修改經 PR 合併到 `main`。
2. dispatch `infrastructure-change-set.yml` 的 `dry-run`，讀 step summary 的每一列（動作、取代、刪除、Paper 主機）是否符合本次任務。
3. 影響 Paper 主機時，先依 `paper-ops` 暫停 Paper 並確認空手，再以同一個 `expected_sha` 與輸入 dispatch `execute`。
4. 確認 Stack `UPDATE_COMPLETE`、直接受影響的資源與 Runtime 安全邊界；失敗時 Stack 停在失敗狀態（不自動回滾），先查 CloudFormation 事件，再修正後重跑。
5. Repository 不保存部署輸出、帳號資訊或 Runtime evidence。

專用長期憑證由獨立 `ai-quant-lab-codex-development-access` Stack 依 `deploy/aws/codex-development-access.yaml` 管理 IAM User、grant 與 permissions boundary；Access Key 本身不進 CloudFormation。Key 只存 Windows Credential Manager／DPAPI，AWS CLI profile 只保存不含秘密的 `credential_process` 與 Region。權限模型是「預設允許、明確拒絕」，以 explicit deny 強制 4 條底線：秘密、永久入口與提權、Live、不可回復的刪除或對外暴露；細節以 `rules/security.md` 為準。開發用憑證不能修改自己的權限，新模型由 Owner 在 AWS Console 套用一次，套用前舊白名單繼續有效。DPAPI 或驗證失敗時立即刪除新 Key；同時最多一把 Active；輪替與撤銷由 Owner 手動執行。

未完成的 infrastructure-change Lambda Broker 路徑已退役，不再需要 Lambda 配額。此簡化不授予 Paper、Broker、Risk、Execution 或 Live 權限。

### 主 Stack change set workflow

`.github/workflows/infrastructure-change-set.yml` 是全自動 OIDC 基礎設施變更的實作。主 Stack 的變更不需要 Owner 開 Console，包含 IAM、刪除與取代。

- **觸發：** 只有 Owner 帳號在 `main` dispatch，`expected_sha` 必須仍是 `main` 最新版。輸入：
  - `mode`：`dry-run`／`execute`；
  - `template`：`previous` 沿用已部署的 template，`main` 用這個 commit 的 `deploy/aws/template.yaml`；
  - `parameters`：要改的參數 JSON，其餘沿用現值。
- **建置：** `build` job 沒有 OIDC 權限，負責跑檢查程式的測試、建置 Host bundle、放置 template，再以 artifact 交給 `change_set` job。`change_set` job 重驗 SHA，不安裝任何套件。
  - 參數改了 `HostControlBundleSHA256` 時，`execute` 只接受這次建置的 bundle；`dry-run` 可以預覽 S3 上已有的 bundle。
- **建立與檢查：** template 與 bundle 以 SHA 命名上傳到 `infrastructure/templates/`／`infrastructure/host-control/`，不覆寫既有物件。接著以 CloudFormation 執行身分建立 `gh-infra-<run>-<attempt>`。
  - `gh-infra-` 前綴保留給 workflow，其他人建立的 change set 不得使用這個前綴。之前 run 留下、從未執行的同前綴 change set 會先被刪除。
  - 所有呼叫都用 Stack 名稱加 change set 名稱。建立、刪除與執行只允許 `gh-infra-*` 名稱；IAM 只在呼叫帶名稱時才看得到 `cloudformation:ChangeSetName`，所以這三種呼叫用 ARN 會被拒絕（run 39346243278 實測）。
  - 查詢（DescribeChangeSet）的請求即使帶名稱也沒有 `cloudformation:ChangeSetName`（run 39358265394 實測），所以 OIDC Role 對主 Stack 的 DescribeChangeSet 不加名稱條件；它只能讀，不能改。
  - `analyze` 與執行前都會核對這次 create 回傳的 ChangeSetId，不符就拒絕。
  - `deploy/aws/infrastructure-change-set.py` 的 `preflight` 檢查 Stack 狀態、參數，以及有沒有殘留的成對 Upgrade 請求。
  - `analyze` 逐列拒絕：
    - Live 資源或內容；
    - 信任 GitHub 卻不是 `runtime-release`／`cloud-operations` 的 IAM Role，或信任任意帳號與其他服務；
    - IAM User／Access Key；
    - 授予 `*`、`iam`／`sts`／Organizations／CloudFormation 權限、以排除法授權或掛清單外 managed policy 的身分；
    - 讀秘密值不在 `RuntimeInstanceRole`、送 SSM 指令不在兩個既有 GitHub Role 的權限；
    - Import、巢狀 Stack、drift 還原；
    - 與請求不符的參數。
  - 刪除、取代與會影響 Paper 主機的列會寫進 step summary。
- **結束：** `dry-run` 刪除 change set。`execute` 以 `--disable-rollback` 執行並等完成；有換 bundle 時，以 `cloud-operations.yml` 的 `status` 驗證主機 SHA。沒有變更的請求以 `no_changes` 結束；未執行的 change set 在失敗或取消時也會刪除。
- **Paper：** Host 安裝程式要求 Paper 已暫停且閒置。影響主機的變更執行前，依 `paper-ops` 讓 Paper 暫停且空手，並在同任務恢復。
- **殘餘風險：** 從 `main` 進到主機的程式（Host bundle、association 指令、user data）以 root 執行，能讀主機上的秘密與執行主機指令。權限設計擋不住這一點，守住它的是 `main` 的審查與 dispatch 時的 guard 確認。Live 字樣的比對只是提醒，不是 Live 的邊界。

身分由獨立 Stack `ai-quant-lab-infrastructure-automation`（`deploy/aws/infrastructure-automation.yaml`）管理，由 Owner 在 Console 建立一次：

- **`ai-quant-lab-github-infrastructure`（GitHub OIDC）：**
  - Trust 在 AWS 端綁定 Repository／Owner ID、`refs/heads/main`、environment `infrastructure-change-set`、workflow 檔與 Owner 的 `actor_id`。
  - 只能對主 Stack 跑 `gh-infra-*` change set，而且必須使用下面的執行身分；只能放置 template 與 bundle 物件，不能直接呼叫其他 AWS API。
- **`ai-quant-lab-cloudformation-execution`（只給 CloudFormation 用）：** 預設允許，以 explicit deny 保留底線：
  - 秘密值與直接控制主機；
  - 永久身分、提權，以及主 Stack `ai-quant-lab-*` 以外的身分；Role 只能交給 EC2／DLM，managed policy 只能掛允許清單內的；
  - 本 Stack、開發用憑證與其邊界；
  - Live 文件與 Live Promotion Role；
  - 對外公開；
  - 刪除主 Stack。
- **開發用憑證的新禁止：** 只能讀取主 Stack 與本 Stack。主 Stack 掛上執行身分後，任何能操作它的人都等於借用該身分，所以基礎設施變更只走 PR → `main` → workflow。

Secrets Manager 的 FinMind、Shioaji 與專用 OpenAI Paper key，以及 SNS Email confirmation 仍由本人管理；不要把秘密貼進聊天、Repository 或 Workflow input。OpenAI key 必須以純文字 SecretString（不是 JSON key/value）寫入 `/ai-quant-lab/paper-decision/OPENAI_API_KEY`，只可在 AWS Console 或經短期 SSO 的 Secrets Manager 寫入，不得經 GitHub input 傳遞。

## Recovery

夜盤 Session Evidence 走既有 Host Gateway，不把 Shioaji 憑證交給 Paper 容器。
合法 flat 訊號在驗證來源、日期及零交易權限後正常 cash；只有非 flat 進場才要求
Bull 與凍結策略的 Regime 資格。Host 失敗階段及白名單錯誤碼寫入有界、去敏的
CloudWatch spool；交易、委託及對帳仍以 Go Runtime 的 append-only SQLite 為準。
日誌鏡像包含當日實際發生的夜盤事件，保留其原交易所交易日。

`agent-paper-rehearse object_key=night-input-YYYY-MM-DD` 在全 Paper／Trial timers
暫停、服務閒置、Live stopped、exact image／活動 Program 可讀時，呼叫同一夜盤
資料及訊號驗證路徑。它不呼叫 Portfolio open／reconcile、不建立正式訊號或授權；
即使得到 long／short，也只回傳驗證結果。恢復排程另走既有零部位／零掛單切版流程。
當日修復跨日後，唯讀演練可回看最近七日內的已完成日盤；這個明確模式只產生演練
收據，不能由歷史資料建立正式訊號、交易 Cycle 或委託。

夜盤資料快取必須是成功且來源、日期、商品、隔離與 current／rehearsal 模式相符的
Session Evidence；錯誤 JSON 或半成品不能因檔案存在而重用。Backtest 完整 reader
判定損壞的快取最多刷新一次。尚未建立 Signal／Authorization／委託的資料準備失敗，
在全新 checked-orders Snapshot、canonical reconcile、零曝險 ledger、原 binding 與
服務／Gate／Live 查核全部通過後，當次維持現金並保留後續 timers；不能拖停隔日。
證據不明或 open／Risk／Broker 交易失敗仍走原 failure-safety，不能因跨日自動恢復。
跨日切版的日盤 selector／receiver gate 會在無網路、無秘密、無 Broker 的候選容器重播最近七日內
最新的 canonical accepted input／proposal；原 Regime 必須仍與原 input 的不可變 market-root 指紋綁定，
但不宣稱重新完成歷史 Regime shadow。若最近 proposal 屬舊契約，收據明示 `not_observed`；只有
夜盤 exact-image 演練仍成功時才繼續。不把休市日偽裝成新的交易日，也不改寫 SQLite。
若 safe-close 已移除活動 Context，下一候選只能由請求明確指定的前一候選 Context 延續；
Host 會驗證前一候選 metadata、release、唯一 context path 及 SHA-256，不能從歷史目錄猜測來源。

Owner 明確批准的當日暫停修復可透過 `paper-daily-migrate` 的
`object_key=<release-id>/paused-repair-YYYY-MM-DD` 立即執行。日期必須是當日台北日期，
且切版前所有 Paper timers 已 disabled／inactive、相關服務閒置、Paper healthy、Live stopped，
再由原子流程驗證 Simulation 零部位、零活動／未知委託。一般 `<release-id>` 切版仍限
08:15 前或 14:00 後。此選項不補送錯過的進場，不更改 Risk 或策略權限。

需要以新映像修復夜盤資料／Signal接線時，使用
`object_key=<release-id>/paused-night-repair-YYYY-MM-DD`。它保留上述安全條件，並把
夜盤輸入演練固定放在 timers 啟用之前；演練失敗即進入原子回滾。一般切版與普通
`paused-repair` 維持原流程，不要求在日盤尚未完成時取得夜盤輸入。

Portfolio 日常資料擷取以獨立 nonce 的唯讀 Broker／Market Context 查詢，Gateway 只接受
其已檢查掛單的 Simulation snapshot，交易命令仍使用原 Portfolio Context。資料擷取
只清理自身 Context 與精確暫存檔，不覆寫或刪除交易 Context、Authorization 或委託紀錄。

- 已知發布失敗由同一次 Go transaction 安全回復；未知 mutation 先保留 Gate／pending，由固定恢復入口證明原執行已終止，不能自動覆蓋。
- Simulation Recovery Gate 只阻止 Paper 啟動、timers 與新風險，不阻止修復程式部署。只有活動 Release 的完整交易 timer set 都是 disabled／inactive、Paper services idle、Live stopped 時，exact-image release 才可在保留 Recovery Gate 的情況下切版；切版不會清除 Gate 或恢復交易。
- `PaperContainerHealthy` 只表示 Paper container 與需要的 Host Broker 是否真的健康；Recovery Gate 或安全暫停本身不再把健康值壓成 0。Gate 存在時 Watchdog 不自動重啟 Paper，但仍會檢查實際服務，真正不健康時照常告警。
- Recovery Gate 存在時，Paper 不得重啟；先以 `agent-paper-recovery-status` 驗證 Simulation 零部位，再完成 Broker Reconcile，最後才由明確的人類批准清除安全 Gate。Portfolio 恢復入口只可在原綁定與全新安全證據全過時回收自身未被觸碰的中斷意圖，不能清除未知或其他安全動作留下的 Gate。
- EBS／Snapshot 災難回復仍是高風險基礎設施操作，不由一般 Image workflow 自動執行；操作後 Paper 保持停止直到 Reconciliation 完成。
- Watchdog 每五分鐘檢查 Paper Container、Host Broker 與 Unix Socket；不健康時自動重建同一 exact digest，失敗則 CloudWatch Alarm。重建前 heal 先以非阻塞方式取得交易 tick 的 `/var/lib/aiql-host/portfolio-runtime.lock`；tick 進行中（含 `docker exec` 委託步驟）就延到下一輪，不在委託途中重啟 Broker 或容器。Live skeleton 不受 Watchdog 啟動。
- `/run/aiql-secrets` 是 tmpfs，重開機即清空。`aiql-boot-secrets.service`（oneshot，`Before=docker.service aiql-host-broker.service`）以 `aiql-agent-paper refresh-secrets` 在容器啟動前把秘密重新複製進 tmpfs：兩把 Shioaji 金鑰必須成功（最多重試 5 次，Status、Reconcile 與安全歸零都靠它們），FinMind token 盡力抓取一次（release 時本來就是選用）；沒有它，`--restart unless-stopped` 的 Paper 容器會因 bind mount 來源消失而起不來。單元以 `RequiresMountsFor=/srv/aiql` 等資料卷掛載後才讀 `paper.current`。抓取失敗不擋 docker，Paper 維持 fail closed，直到下一次 release 或手動 `aiql-agent-paper refresh-secrets`。

## 專案 Context

互動式開發 Agent 需要的工作規則（`CLAUDE.md` 與 `.claude/`）、Runtime 政策（`rules/`）、CLI 契約與有效 Context 都在 Repository；`.claude/` 不進 Runtime 映像。秘密、資料、SQLite 與營運狀態在 AWS。Agent 唯一可用的 AWS 身分是版本化 Decision 批准、以 permissions boundary、DPAPI 與 `credential_process` 限制的開發用憑證 profile，不得複製成其他 User、Key 或 Runtime 能力。

## 個人量化改善的開發變更

新版本的盤中 advice_only、獨立安全 Context、如實完成回報與持久研究試驗紀錄，只在對應 exact-image 發布後生效。部署前仍須核對原 Paper 狀態及 Recovery；Repository 的開發完成不代表已恢復正式排程。

官方 Codex JSONL 的 turn.completed 用量會以 agent.usage 寫入既有 Operation Log，只保留實測 input/output/cached tokens 與模型，沒有帳單就不估造金額。固定決策使用完整而有界的版本化 Prompt，project_doc_max_bytes=0 避免自動載入 Repository 內任何專案指示檔；Risk、Broker、Context 與輸入驗證仍由程式強制執行。來源：https://learn.chatgpt.com/zh-Hant/docs/non-interactive-mode 、https://learn.chatgpt.com/docs/config-file/config-reference 。

Paper 編排 Source 是 `cmd/quant-paper-control` 與 `internal/papercontrol`；`internal/paperday` 提供唯一 Plan 與共用觀察模型。Owner 的所有 Host 動作都是 `aiql-agent-paper <action>`；SDK 與模型 Adapter 只承接固定外部能力。Host 控制 binary 以 Linux ARM64 編譯並驗 source revision／hash，絕不進交易 Runtime image；真 systemd 測試使用另一個私有 Host test binary，Runtime QA binary 也不能匯入 privileged Host package。

`component=host-control` 只驗證並產生可重現包。正式發布由 `infrastructure-change-set.yml` 從 main 重建同一包、上傳 `infrastructure/host-control/<sha>.tar.gz`，再以參數 `{"HostControlBundleSHA256":"<sha>"}` 建立、檢查並執行 CloudFormation change set（見「主 Stack change set workflow」）。Installer 保存原 bytes、模式、owner 及不存在狀態，替換失敗復原；完全相同 bytes／unit 的後續 association 不得再次暫停活動 Paper。

首次 Go 接管須同時更新 Host 與 Runtime。先準備 exact image、同權限 candidate、隔離驗證與原活動 binding，再把固定七欄位升級請求上傳 `paper-controls/<request>.json`，由 `PairedPaperUpgradeRequestKey`／`PairedPaperUpgradeRequestSHA256`／`PairedPaperUpgradeMode=apply` 綁定同一 change set。請求包含 `paper_upgrade_schema_version=1`、`expected_before`、`target`、`host_bundle_sha256`、`issued_at`、`expires_at`、`night_input_date`；`expected_before` 含 Release／image／Context／Program；`target` 只含 `release_id` 與 `image_digest`，Context／Program 由 Host 從 SHA 驗證過的 `prepared.json` 推導並回傳在結果中，切換後須與活動 binding 比對。請求由 `scripts/paper-upgrade-request.py` 產生，apply 效期最多三十分鐘，而且整個 Upgrade 必須在效期內完成，逾期視為已知失敗並回復。Go 實作是 `internal/papercontrol` 的 `deployment_upgrade.go`（apply）、`deployment_activation.go`、`install_paired.go` 與 `deployment_recover.go`（recover）。

這個 change set 會更新 SSM Association 與 Document，超出開發用憑證邊界。Go 接管時依 `workspace/decisions/2026-10-19-go-paper-takeover.md` 決定 1 由 Owner 在 Console 執行；之後的 apply、cleanup 與 recover 都經 `infrastructure-change-set.yml`，以參數帶 bundle SHA 與三個 `PairedPaperUpgrade*` 值，先 `dry-run` 再 `execute`。Agent 不以開發用憑證執行、回滾或取消主 Stack 的更新。

此成對 change set **必須停用自動回滾執行**（CLI 的 `aws cloudformation execute-change-set --disable-rollback`，Console 的「保留成功佈建的資源」）。Go transaction 負責已知失敗的成對回復；CloudFormation 不得在未知 mutation 後自動覆蓋新 Host。未知時維持失敗 Stack、Gate 與原 pending，使用同一原請求及 `PairedPaperUpgradeMode=recover` 查核原程序／容器世代已停止後安全收尾，不重送 create／admit／activate。恢復可能只得到 `paused`，仍須依原 `paper_was_active` 完成安全 resume。一般 release、daily migration 與 Trial switch 的未知結果用 Owner main 的 `paper-release-recover`，`object_key` 為該原 pending 的 exact digest；不得藉此建立新 Context 或權限。一般同入口重試不能繞過尚未提交的 mutation，只能由正式恢復查核收尾。

Upgrade 以 `paper_was_active` 決定終態：原本在跑時成功後啟用目標的完整 timer set；原本已暫停（包括 Owner 手動暫停）時保持暫停。成功的 Upgrade 不恢復 review timer，要另經 `paper-review-enable`。

啟用前完成的 Go 恢復證據及正式 commit 邊界必須可持久判別。啟用後只剩備份清理失敗時，保留已驗證 target 的風控，不因清理失敗切回舊版；後續僅清理自有備份，不能恢復 Owner 後來手動暫停的 timer。切換是單向的：成功後 Go 清除自己的復原身分，`recover` 不能再執行，沒有退回舊 Bash Host 的路徑；舊 bundle 與 image 保留在 AWS，但不是自動退回路徑（決定 4）。成功後移除短期請求與已不再被 Stack 引用的暫存物，清空 paired request parameters；保留目前正式 Host bundle。

人工指定單日不交易：`paper-strategy-switch` 使用 `selection_mode=manual`、`strategy=cash` 與目標 `trial_date`，08:15 前寫入 SQLite；當日跳過 AI 與 Signal 計算，翌日恢復預設 AI 選擇。
