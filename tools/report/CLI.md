# Report CLI

Report CLI 整理已存在的 Artifact，不自行補寫投資理由或績效。

```text
report daily --cycle <date>
report audit --cycle <date> [--release-id <id> --scope-manifest <release-scoped-audit.yaml>]
report decisions --status pending
report tool-gaps --status unresolved|resolved|all
report agent-performance --from <date> --to <date>
report ai-cost --observation <observation.yaml>
report ai-cost-supersede --rejected-report <rejected.json> --corrected-report <corrected.json>
report ai-cost-remediate --breach-report <rejected.json> --remediation <remediation.yaml>
report validation --validation <validation_id> --cycle <YYYY-MM-DD>
report readiness --readiness <readiness_id> --cycle <YYYY-MM-DD>
report live-readiness --assessment <assessment.yaml> --context <paper-context.yaml> [--dry-run]
report risk-stress --stress <stress_id> --cycle <YYYY-MM-DD>
report alert --incident <incident.yaml> --context <task-context.yaml> [--db <runtime.sqlite3>]
report alert-receipt --alert-id <alert-id> [--db <runtime.sqlite3>]
report automation-run --contract <automation-contract.yaml> --cycle <YYYY-MM-DD> --schedule-id <id> --scheduled-at <ISO-8601含時區> --phase start
report automation-gate --contract <automation-contract.yaml> --cycle <YYYY-MM-DD> --schedule-id <id> --start-record <ledger.json> --control-plane-status verified_active|verified_paused|activation_pending|unknown|not_applicable [--control-plane-record <json>] [--dependency-record <terminal-ledger.json>] [--new-risk]
report automation-run --contract <automation-contract.yaml> --cycle <YYYY-MM-DD> --schedule-id <id> --phase terminal --start-record <ledger.json> --outcome <outcome> --run-artifact <run.yaml> [--gate-record <ledger.json>] [--transaction-state safe_cash|flat_reconciled|risk_rejected_zero_order_reconciled|protected_exposure_monitored|unsafe_or_unknown] [--governance-state not_required|async_pending|async_completed|async_failed] [--control-plane-record <json>] [--new-risk-attempted --control-plane-status verified_active]
report automation-watchdog --contract <automation-contract.yaml> --cycle <YYYY-MM-DD> --schedule-id <id> --scheduled-at <主要預定ISO-8601含時區>
report automation-config-inspect --automation-id <id> --runtime-status not_queried|unknown_handler_unavailable|configuration_verified_state_transition_not_required [--registry-snapshot <release-registry.yaml> --release-id <release-id>]
report automation-runtime-inspect --automation-id <id> --release-id <release-id> --scenario-id formal-control-plane-same-identity-runtime-smoke --actor <qa-owner> --qa-plan <frozen-plan.json> [--configuration-observation <automation-config-inspect.json>]
report heartbeat-automation-inspect --automation-id <id>
report heartbeat-automation-verify --automation-id <id> --contract <heartbeat-verification-contract.yaml> --heartbeat-receipt <formal-heartbeat-receipt.json>
report automation-control-plane-confirm --automation-id <id> --expected-status ACTIVE|PAUSED --official-update-result succeeded --requested-at <ISO-8601含時區>
report automation-readiness --contract <automation-contract.yaml> --cycle <YYYY-MM-DD> --label <日盤或夜盤> --required <schedule-id> [--required <schedule-id> ...] --qa-decision <canary-entry-decision.json>
report automation-canary --contract <automation-contract.yaml> --label <日盤或夜盤> --required <schedule-id> [--required <schedule-id> ...] --qa-decision <canary-entry-decision.json>
report operational-qa-plan --plan <operational-qa-test-plan.yaml>
report operational-qa --result <operational-qa-result.yaml>
report governance-bundle-verify --bundle <post-boundary-governance-bundle.yaml>
report operational-preflight --manifest <operational-preflight.yaml> --target offline_release|paper_runtime
report operational-preflight-supersede --superseded-result <old-result.json> --corrected-result <new-result.json>
```

一日 AWS Trial 使用 `control_plane.kind: qualified_single_day_paper_trial` 的日盤 Frozen Plan。初次 Canary 的六個固定情境只能引用同一份 `trial_native_evidence`：核對 exact Context／image、實際測試輸出、13:43 主退出與13:44備援、SQLite 控制演練、正式 SSM 最終結果，以及暫停狀態。此 adapter 只接受 `canary_entry`，不把模擬時鐘或現金日當作真實完整交易週期。

輸出必須區分事實、Agent 判斷、Tool 結果、未知事項與待批准決策。

Report不可變輸出一律先在同目錄完成UTF-8 bytes寫入，再以不覆蓋既存路徑的原子排他發布；既存bytes完全相同才視為冪等，不同內容固定`report_conflict`。寫入失敗不發布部分檔案，並發建立不得以最後寫入者覆蓋先建立者；`validation`與Alert可變來源快照同樣使用此機制。

RC10 補充：綁定 `--release-id` 與 `--scope-manifest` 的 Audit 使用
`release_scoped_audit_manifest_schema_version: 2`。Scope 必須綁定同一 Release、cycle、Change Set 與
Artifact Inventory；`safe_artifacts` 必須完整等於 Change Set 候選清單扣除 Scope Manifest 本身，不接受部分清單、
重複路徑、絕對路徑、`..`、symlink、`.env`、Runtime／Automation Control Plane 或任何
`workspace/release-preflight/traces/**` 路徑。quarantine 只能使用受控 selector 與已宣告
`raw_paths_listed: false`、`raw_content_accessed: false`、`safe_index_only: true` 的安全索引，
不得列出或雜湊隔離原文。Scope 另須固定零 Canary／零新風險／零 Live 權限；此結果不能冒充全域 Audit 通過。
Release-scoped Audit Artifact 使用 schema 3，原生保存與 CLI envelope 完全相同的 `run_id`；缺少或不一致時不得
將 stdout Run 與不可變 Audit Artifact 視為同一份合格 Receipt。
`heartbeat-automation-inspect` 與 `heartbeat-automation-verify` 是獨立於 Cron 的零交易權限契約：它們只接受 `kind=heartbeat`，以單次bytes快照同時解析並計算Config／Contract／Receipt SHA-256，並驗證 Heartbeat Automation 的 Kind、
Definition、Registry、正式 Runtime Receipt 與零投資／Risk／Broker／新風險／Live 權限；不會建立
Paper 狀態轉移、Canary 或 Live 權限，也不輸出 Prompt 或 target Thread ID。

全部契約命令均已實作：

- `daily`：依 cycle 整理既有 Daily Report、Workflow Run 與尚未被有效 Decision 取代的 pending Decision，使用來源指紋產生不可覆寫摘要；不補寫投資理由。
- `audit`：手動Repository維護或Milestone命令，不屬每日研究、Paper或盤後流程。它驗證YAML／JSON、一般Evidence、Execution Event Hash Chain、Memory、Context、Automation、QA、Cost與`.env`禁令並輸出不可覆寫JSON Audit；日常流程不得用無關歷史Artifact結果阻塞當次已通過的交易安全與Reconciliation。綁定`--release-id`與`--scope-manifest`時維持Release-scoped Audit。
- `decisions`：依 Decision Frontmatter 的實際 status 篩選，並驗證 `approved`、`rejected` 或 `superseded` Decision 的一筆或多筆 `supersedes.path`、SHA-256、`impact_scan_status: completed`及`unresolved_items: 0`；通過驗證的歷史 Decision不再列為活動事項，仍以`superseded_history`保留完整稽核鏈。Tool不依文字或實作結果推測批准。
- `tool-gaps`：以不可變 Tool Gap 原文的 SHA-256 驗證 `workspace/tool-gaps/resolutions/` 中的 Resolution。原文不會被改寫；只有一筆格式、路徑與雜湊都相符的 `status: resolved` Resolution 才會使有效狀態成為`resolved`；多筆同時相符時為`resolution_ambiguous`，保留在`unresolved`中。舊檔案若已明確標記`resolved_*`，會保留其原狀並不再列入`unresolved`，但不會被冒充成新版雜湊綁定 Resolution。`unresolved`會列出尚未有效結案的缺口，`all`保留完整生命週期；此報表不授予投資、Risk、Execution或Live權限。
- `agent-performance`：統計指定期間 Handoff Artifact 的來源 Agent 與狀態；這是活動統計，不是投資績效評分。
- `ai-cost`：只在有可信Provider Usage、明確成本異常或週期性預算檢討時，驗證活動Policy、模型路由、Usage證據與代理用量並建立不可變JSON Cost Report；沒有Usage時不建立全為`null`的例行Artifact。數量或預算超標輸出`cost_warning`並通知，不阻止研究、Paper、Release或安全工作；模型路由錯誤、捏造Usage或Evidence不符仍拒絕。此命令不取得投資、Risk、Execution或Live權限。
- `ai-cost-supersede`：只允許將同一營運內容被錯誤分類為`no_exposure`的成本拒絕，經雜湊綁定修正版證實為`failed_gate`後封存為不可變Supersession。原始Report與Observation不會被改寫或刪除；路由、Policy、Proxy Usage、Provider Usage、權限聲明或其他成本違規不同時一律拒絕。Audit只接受唯一、完整且零權限的Supersession鏈。
- `ai-cost-remediate`：只處理真實且必須永久保留的歷史成本違規。Remediation Manifest必須精確綁定原Cost Report、Incident、已批准且影響掃描完成的Decision、根因、修復控制及測試／Audit Evidence SHA-256；所有根因都必須是`fixed`，建立當下所有證據都必須以目前內容重驗。命令建立不可變`remediated`Artifact，使原違規仍在Audit中顯示但不再永久阻斷不相關的未來Release。後續合法修改已封存的實作、CLI契約或測試時，歷史Audit改驗證Remediation內保存的建立時雜湊與Artifact內部一致性，不把新版程式誤判為舊修復遭竄改；Incident、Decision、離線驗證與影響掃描等不可變治理證據仍必須以目前檔案重驗。它不是Supersession，不會刪除違規、不會降低Cost Policy門檻，也不授予投資、Risk、Broker、Paper或Live權限。缺少、竄改或多重Remediation一律失敗關閉。
- `validation`：讀取並驗證既有 Validation 與 Backtest Artifact 的雜湊，產生不可覆寫的繁體中文報告，不新增投資理由。
- `readiness`：驗證 Readiness 與其 Plan、Enriched Run、Validation 及家族試驗證據雜湊，整理帳戶權益、保證金、PSR／DSR、Portfolio 邊際結果、未通過閘門及下一步；不修改門檻或策略生命週期。
- `live-readiness`：驗證版本化Paper Context、Protocol、Strategy State、六個Evidence Domain及全部SHA-256，確定性輸出`insufficient_evidence`、`continue_paper`或`recommend_first_live`。支援`strategy`與`portfolio`兩種目標：
  - `strategy`必須精確匹配Context `strategies`清單中的一個成員；若Context沒有`strategies`，才可相容舊式單一`strategy`欄位。Tool驗證該成員的Library、State、Config、Qualification引用與Protocol成員資格。
  - `portfolio`必須精確匹配Context `portfolio_policy`，驗證Context內全部策略成員、全部成員引用與Protocol成員集合，並驗證固定選擇規則、最大入選策略數、最大總口數、最大計畫風險及Alignment CLI。任一成員不可只靠舊式`strategy`相容欄位代替。
  - Assessment schema 3使用`target.type/id/version`明確綁定目標。Schema 2保留相容：`strategy_id/strategy_version`若精確匹配Context策略或Portfolio Policy，Tool可推斷目標；但Schema 2的`portfolio`Assessment最高只能`continue_paper`，不能得到`recommend_first_live`。
  - 多策略成員重複、目標不唯一、Policy或Protocol不一致、引用缺失或SHA-256不符時失敗關閉。
  - 舊式未綁雜湊Evidence不能得到`recommend_first_live`；任何結果都不啟用Live、不入金、不改策略狀態。
`live-readiness` 的 `--context` 必須與 Assessment `paper_context.path/sha256` 完全相符。若它同時是完整有效的全域 Selector Context，輸出 `context_selection_source: active_task_selector`；否則，只要它是 `workspace/context/` 內具 `context_id/version` 的明確版本化 Context，輸出 `context_selection_source: explicit_versioned_context`，且不得切換或覆寫並行工作的 `active-task.yaml`／`current-task.yaml`。Selector 只在來源為 `active_task_selector` 時納入本次 Evidence；明確版本化 Context 的隔離仍由 Assessment 精確綁定、Context 身分、Protocol、成員唯一性、Strategy State 與全部 Evidence SHA-256 強制。

- `risk-stress`：驗證既有 Risk Stress Artifact 與 Backtest、Execution Profile、投資授權及市場資料證據雜湊，產生不可覆寫的繁體中文帳戶風險壓力報告；不重算、不調參、不批准交易。
- `alert`：由 Go Report 路由驗證 Incident、活動 Context 通知政策及來源證據雜湊，將去識別 Alert 以冪等方式寫入 `workspace/runtime/ai-quant-lab.sqlite3`；允許明確 `--db` 覆寫。Repository 不建立逐封 JSON Outbox、Receipt 或來源快照；正常告警不外寄。正式嚴重度為`warning`、`critical`與`major_anomaly`；相容輸入`major`會正規化為`major_anomaly`。SQLite 的 Alert 與 Delivery Event 是唯一正式資料源。
- `alert-receipt`：由 Go Report 路由以 `--alert-id` 只讀查詢 Runtime SQLite 中由 Go Runtime 自動寫入的投遞狀態；不能輸入 Provider ID、手動建立或偽造回執。輸出只含去識別狀態、Attempt、失敗分類、Provider ID 雜湊與時間，不含收件地址、Provider 原始 ID、Token 或 Secret。`unknown` 結果固定不可自動重送；只有明確 `failed` 才可依 Runtime 政策重試。
- `automation-run`：依版本化 Automation 驗證契約封存排程的實際啟動或交易安全終態。`start`必須提供`--scheduled-at`，固定時間排程會驗證其與契約完全一致；`terminal`則只接受已驗證的`--start-record`，預定時間唯一由該Ledger取得，不得重複輸入。新版契約另要求`transaction-state`與`governance-state`；前者必須符合Outcome的交易安全狀態，後者可為非同步治理狀態。命令會核對 Tools Registry 中的 Automation ID 與時間規則仍未漂移，再以時限判定是否準時；即使遲到也會留下不可變證據並回傳非零結果。完成交易安全Ledger不代表策略有效、治理已完成、Paper成交品質或Live資格。
- `automation-gate`：在任何建立新風險之前，驗證同週期啟動時效、必要前置終態與控制面。新版契約要求`verified_active`另綁定`automation-control-plane-confirm`產生的同一Automation、目前仍有效且僅限Paper的控制面Evidence，不能只靠字串聲明。`activation_pending`只可在契約明確允許時使用，終態前仍須轉為`verified_active`；其他不明狀態一律輸出`new_risk_permitted: false`並以非零結果停止新風險。它不會代替 Risk Tool 或改變任何排程。
- `automation-watchdog`：固定時間排程的確定性入口。主要視窗可回傳`run_primary`；缺少Start Ledger且仍在原截止內時只建立一次不可變`retry_authorized` Claim；已有Start／Terminal時短路，超時時`fail_closed`。它不會呼叫Agent、Broker或自動重送委託，呼叫端只能依Action執行或停止。
- `automation-config-inspect`：解析指定ID的本機Codex Automation TOML，以SHA-256核對明確選定的Tools Registry並保存去敏設定觀測。未指定`--registry-snapshot`時來源固定是現行main Registry；離線候選Release必須同時提供`--registry-snapshot`與`--release-id`，不會偷偷fallback到main Registry。Versioned Registry snapshot的`automation_definition_sha256`綁定不可變Definition YAML，TOML exact config仍獨立核對；YAML byte SHA與TOML normalized definition SHA屬不同hash domain，不得硬設相等。Registry可明確宣告`prompt_binding_mode: inline_content`，此時TOML的inline Prompt必須與Registry綁定的Repository Prompt逐行完全相同，且Repository原始bytes SHA-256仍必須等於`prompt_sha256`；只容許正式Handler省略檔尾換行，不接受文字漂移。未宣告時維持既有path模式。輸出永遠是`runtime_verified: false`；它不能證明Scheduler已載入、下一次執行或歷史Run，正式Handler不可用時必須明示`unknown_handler_unavailable`。只有零submitted、零部位、目標為降低風險的`PAUSED`且設定與選定Registry雜湊全部相符時，才可使用`configuration_verified_state_transition_not_required`；它只證明不需要重複轉移，不能用於`ACTIVE`、新增風險或Live。
- `automation-runtime-inspect`：正式Scheduled Task啟動後，以`ops release verify`回傳的Frozen QA Plan路徑作為`--qa-plan`；建立前PAUSED Config Observation由該Plan唯一的plan-only optional binding推導，若另傳`--configuration-observation`則必須完全一致。它以單次`read_bytes → SHA-256 → parse`快照驗證Plan、Definition、Observation、Release schema 2 Semantic Gate、Prompt、Contract、Registry與目前Automation TOML；Registry固定綁normalized Definition，Runtime只允許`status／updated_at`轉移，不把允許的狀態轉移誤判成靜態漂移。Frozen Plan可保留`ACTIVE／PAUSED`狀態白名單，但本實作只有在目前狀態仍為`ACTIVE`、`updated_at`可直接證明啟用落在受限觸發窗口內時才產生收據；若Inspector看到`PAUSED`且正式控制面沒有可驗證的activation history，必須fail closed且不產生Source Evidence或Receipt，禁止用PAUSED更新時間反推ACTIVE視窗。接著只透過同一條官方`codex app-server`唯讀連線執行`thread/list`、逐筆`thread/read(includeTurns=true)`、`config/read(includeLayers=true)`及`remoteControl/status/read`；只有唯一合格Automation Task、十五分鐘新鮮度、wrapper ID／name、cwd、Git、Prompt、`host_id=local`、獨立去敏安裝指紋與effective sandbox／approval全部一致時，才寫入內容衍生檔名的UTF-8不可變Source Evidence與Runtime Identity Receipt schema 2。Source保存canonical request／response projection hash、Report producer SHA、完整零交易權限與`cryptographic_issuer_signature: unavailable`；來源保證是procedural native evidence，不宣稱密碼學不可偽造。正式控制面不提供provider actual model／reasoning或activation history時固定輸出`null／unavailable`，不得補造`activation_count=1`。本命令不顯示Prompt、Automation memory、原始host／installation ID、Codex home、帳號或秘密；不執行`ops qa runtime-smoke`、不證明handler已執行、不宣稱Runtime QA passed，也不建立、修改、啟用或執行Automation。後續必須在同一正式Task使用收據與其唯一`thread_id`呼叫`ops qa runtime-smoke`，並另以post-runtime PAUSED Observation閉環。
- `heartbeat-automation-inspect`與`heartbeat-automation-verify`：兩者與Cron設定檢查共用Definition SHA及exact config SHA雙重驗證；Registry提供任一雜湊就必須精確相符，同時提供時兩者都必須通過。Config、Contract與Receipt均以同一份記憶體bytes快照完成解析與SHA-256，禁止A內容搭配B雜湊。`updated_at`等動態欄位造成的exact config漂移一律failed closed。Inspect固定`runtime_verified: false`；Verify只有正式Heartbeat Runtime Receipt可證明該Heartbeat delivery，設定觀測本身永遠不能冒充Runtime execution或Paper狀態轉移。
- 歷史`automation-control-plane-confirm`只驗證建立時封存的設定快照、Definition雜湊、Registry檢查與零權限標記；合法更新同一Automation後，不要求舊Definition繼續等於目前Registry。任何用於當下Paper新風險的確認仍必須以目前設定、目前Registry與有效時限重新嚴格驗證。
- `automation-control-plane-confirm`：僅在目前Codex Run已由正式Automation Tool成功設定精確Automation ID與狀態後呼叫。命令重新讀取本機TOML，驗證狀態、RRULE／Prompt／模型等排除動態狀態後的Definition SHA-256與Registry完全一致，建立短效且不可變的Paper狀態轉移Evidence。它只證明該次正式Tool狀態轉移及設定落盤，不證明Scheduler已觸發，固定`live_acceptable=false`；Tool結果不是`succeeded`、設定不符、時間過期或定義漂移時一律拒絕。
- `automation-readiness`：以同一週期所要求的啟動／終態 Ledger、Run Artifact SHA-256、契約定義的`readiness_success_outcomes`、交易安全狀態及同一Release的`canary_entry: passed` Operational QA Decision產生不可變營運就緒判定。QA Decision、Frozen Plan、Contract或Evidence漂移時拒絕。`control_plane_unknown`、`completed_with_major_anomaly`、`failed_closed`及`blocked_missing_dependency`即使準時完成也不得計入Canary。`stopped_risk_rejected`只有在`transaction_state=risk_rejected_zero_order_reconciled`時可計入。`operational_ready`只代表指定排程的時效、安全結果與交接證據完整；它不代表策略有效、Paper成交品質或Live資格。
- `automation-canary`：只彙整同一Contract、Release、QA Decision與required schedules的hash-bound Readiness Artifact，最近連續完整市場週期達到契約門檻時輸出`canary_passed`。它是後續`operational_ready` QA Result的Evidence，不會自行升級Release、不增加新風險、不擴大Paper、不影響Live。
- `operational-qa-plan`：schema 1維持既有 Automation 契約。schema 2專用於`control_plane.kind: windows_service`：必須綁定同一Release的`service_definition`、Contract、Context、Model／Cost Policy、Scope、舊Automation Definition與其已驗證為`PAUSED`的Observation，並驗證`AIQuantLabRuntime`的`WIN32_OWN_PROCESS`、`NT AUTHORITY\LocalService`、`Manual`、零交易權限與binary／runtime config／handler SHA-256；舊Automation證據絕不能充當Windows Service Runtime Receipt。schema 2必須包含精確`formal-service-same-identity-runtime-smoke`與`formal_windows_service_runtime_smoke`層，以及日盤、夜盤、跨午夜Coverage。Plan Source與Frozen Artifact均使用單一bytes快照解析及雜湊。
- `operational-qa`：schema 1維持既有 Automation Runtime Evidence 驗證。schema 2僅接受與Frozen Windows Service Plan相同Release／QA Plan／Service definition的原生receipt，並核對`AIQuantLabRuntime`、`WIN32_OWN_PROCESS`、LocalService、Manual、觸發前後Stopped、process／host identity、bundle／config／handler SHA與零交易限制；Automation receipt不得替代。schema 2的`canary_entry`另要求`post_runtime_stopped_observation_verified`與`legacy_automation_paused_verified`，任一Evidence缺失、漂移、failed或unknown均阻止Canary。
- `governance-bundle-verify`：只讀驗證 post-boundary QA Terminal Bundle。它把已完成 Change Set／Inventory／Schema 3 Scoped Audit 視為受測輸入，並驗證其後生成的獨立 Operational QA Handoff、Release Manager Decision、最終 Decision Impact Scan 與 Bundle Manifest 的 SHA-256、時間順序、角色分離、零未解項目及零權限語意。這四類證明輸出不得出現在原受測 Change Set，且不得修改任何受測候選；命令不寫入 Repository Artifact，因此通過後不會再產生下一輪待驗證輸出。通過只代表治理提交封裝可驗證，不是 Release QA、Runtime、全域 Audit、Canary、Paper 新風險或 Live 放行。
- `operational-preflight`：驗證已由基金經理人確認的Architecture Scope、依策略實際Signal／Execution／Holding／Exit時段自動選取且不多不少的離線情境、全部Evidence SHA-256及零權限擴張聲明。日盤限定策略不需要夜盤交易情境；夜盤與跨午夜的平台相容性仍由Operational QA驗證。`offline_release_ready`只證明可提交離線變更；Paper Runtime另須同一Frozen Plan的`operational_ready: passed` QA Decision、正式控制面`verified_active`及至少三個不同完整週期的Schema 3 `operational_ready` Readiness，否則固定輸出`runtime_canary_pending`。它不驗證策略Edge、不擴張Paper、不啟用Live。
- `operational-preflight-supersede`：只處理同一個`preflight_id`、`release_id`、Target與完全相同非雜湊內容，因來源檔在首次Result封存後才完成定稿而造成的Evidence SHA-256漂移。命令要求原Result目前僅因雜湊完整性失效、修正版Result目前完整有效，並建立唯一、不可變且同時綁定兩份Result SHA-256的Supersession；原Result、修正版與來源證據一律保留。任何情境、判定、權限、資金、Risk、Broker、Paper或Live內容差異都拒絕，Audit遇到缺少、竄改或多重更正鏈時仍失敗關閉。
- `audit --release-id ... --scope-manifest ...`：Schema 2 維持既有安全索引模式並拒絕所有 Trace 原文。Schema 3 可額外宣告 `qualified_native_trace_boundary`，接受歷史 Release Manifest schema 1，或已明確啟用 `semantic_cross_binding_validation` 的 schema 2；Release與Gate的schema version都必須是精確整數，布林值或浮點數一律拒絕。其餘只接受同時被同一 Release Manifest 與 Builder Preflight Manifest 綁定、雜湊一致、原生 `passed`、零 Live／Broker、候選 Definition 已驗證而正式設定與 Runtime 身分仍明確未驗證的 Trace。Candidate Bundle schema 2 必須由與Ops相同的完整Candidate Graph loader重算Definition、Prompt、Alias、Authority與候選digest；不能只靠Bundle自稱的布林欄位通過。schema 2 缺少、關閉或降級 Semantic Gate 時固定 fail closed；全部合格 Trace 必須完整納入 Change Set，不得選擇性省略。Schema 3 另會驗證 Change Set 與 Artifact Inventory 的互相綁定，以及 Restricted Evidence Inspection Contract、Post-boundary Terminal Evidence Contract、Runtime Artifact Classification Policy 的目前 SHA-256；Terminal Governance Bundle 會以相同邊界重新驗證。每次執行都必須產生綁定當次 `run_id` 的唯一不可變 Artifact，並保留相同輸入的穩定 `audit_identity_sha256`，讓 Owner 與獨立 QA 可各自取得原生收據而不互相覆寫或衝突。任何 protected、quarantine、unsafe、raw token、non-qualifying、Manifest 外或 Builder Manifest 外 Trace 仍只可用安全索引且固定 fail closed。

`validation` 遇到 `short_circuit_reason=integrity_failure` 時，改以雜湊相符的 failed baseline Run 產生報告，列出完整性錯誤與未執行證據群組；不得顯示、補寫或推測不存在的報酬、Sharpe、Drawdown、交易數、參數或成本結果。

Audit 從 2026-07-24T17:41:00+08:00 起強制阻斷新 Evidence 缺口。啟用前已存在且無法還原的歷史 Evidence 會明確列為 `legacy_pre_audit_integrity`，不會被標成已通過或靜默刪除；當前事件鏈或 Evidence 失敗仍以非零 Exit Code 停止 Workflow。

Audit另驗證`reports/cost/`內AI Cost Report的Policy Evidence、路由一致性、硬上限、unknown Provider Usage空值及零投資權限標記；受限的AI Cost Supersession必須保留原始與修正版完整雜湊鏈，否則仍失敗關閉。
