# Ops CLI

Ops CLI 是AI Quant Lab唯一的SQLite營運協調介面。Agent不得直接下SQL。

目前正式 Paper Runtime 在 AWS Linux；從 Source 到現有 Portfolio Paper 配置的入口見 `docs/operations/aws-cloud-runtime.md` 與 `.github/workflows/paper-release.yml`。下方 Windows Service／Automation QA 命令與範例是歷史 schema 和舊控制面相容契約，不能當作目前 AWS Paper 部署或啟用步驟。現行部署仍須以活動 Release、Context／Program、精確映像、正式 timer／service 及 SQLite 實測核對。

`paper-decision submit` 使用 Input schema 2。輸入的 `market_roots` 綁定 Context 指定資料目錄的完整 JSON／JSONL 路徑、內容指紋與檔案數；不接受舊版 `market_files` 清單。Runtime 在決策接收時重新核對完整目錄，新增、刪除或修改資料都會使原輸入失效。

## 權限

- 管理Release、Cycle、Schedule Claim／Lease／Heartbeat／Terminal、Dependency、
  Runtime Event、Artifact Outbox及Alert。
- 不選市場、策略、方向、資金或口數。
- 不呼叫Market、Portfolio、Risk或Broker，不讀取任何秘密環境變數。
- 不啟用Live、正式帳務、Simulation、CA或正式委託。

## 共同選項

```text
ops [--db <path>] [--format json|text] <command>
```

未指定`--db`時使用`workspace/runtime/ai-quant-lab.sqlite3`。資料庫、WAL及SHM不得提交Git。

## 命令

```text
ops health
ops db init|status|migrate|verify
ops contract derive --source <contract.yaml> --target <new-contract.yaml> --version <x.y.z> --release-id <id> --evidence-rule <rule.md> --created-at <ISO-8601>

ops release create --manifest <release.yaml>
ops release diff --release-id <id>
ops release freeze --release-id <id> --qa-plan <frozen-plan.json>
ops release verify --release-id <id>
ops release authorize-pre-canary-smoke --release-id <id> --bundle-manifest <manifest.json> --runtime-config <runtime.json> --preflight <offline-preflight.json> --actor <qa-owner> --output <workspace/qa/authorizations/name.json>
ops release activate-canary --release-id <id> --preflight <result.json> --configuration-evidence <artifact> --qa-decision <canary-entry-decision.json>
ops release activate-experimental-paper --release-id <id> --entry <entry.json> --task-context <runtime-context.json>
ops release promote-operational-ready --release-id <id> --qa-decision <operational-ready-decision.json>
ops release retire --release-id <id>

ops cycle open --release-id <id> --trading-date <YYYY-MM-DD> [--rehearsal]
ops cycle status --cycle-id <id>
ops cycle readiness --cycle-id <id> --contract <contract.yaml> --required <schedule-id> [...]
ops cycle finalize --cycle-id <id> --state transaction_safe|governance_pending|completed|failed_closed

ops schedule claim --cycle-id <id> --schedule-id <id> --attempt <n> --scheduled-at <ISO-8601> --claimant <id> [--lease-seconds <n>]
ops schedule heartbeat --cycle-id <id> --schedule-id <id> --attempt <n> --claim-token <token> [--lease-seconds <n>]
ops schedule terminal --cycle-id <id> --schedule-id <id> --attempt <n> --claim-token <token> --outcome <value> --transaction-state <value> --governance-state <value> [--artifact <path>]
ops schedule watchdog --release-id <id> [--cycle-id <id>] --contract <contract.yaml>

ops dependency observe --cycle-id <id> --schedule-id <id> --dependency-id <id> --status passed|failed|unknown [--evidence <path>]
ops dependency status --cycle-id <id> [--schedule-id <id>]

ops evidence export [--output-root <directory>] [--complete-chain]
ops evidence verify --evidence-root <directory>
ops evidence rebuild --evidence-root <directory> --target-db <path>

ops preflight build --release-id <id> --output <manifest.yaml> --scenario <scenario.yaml> [...]
ops preflight run --manifest <manifest.yaml>
ops replay cycle --scenario <scenario.yaml> [--trace-output <path>]
ops replay definition-derive --source-release-fragment <old-release-id> --target-release-fragment <new-release-id> --contract <contract.yaml> --target <candidate-definitions.yaml> [--automation-id <existing-id>] [...] [--versioned-definition <definition.yaml>] [...] [--source-alias <old-id>=<new-id>] [...]
ops replay scenario-derive --source <scenario.yaml> --target <new-scenario.yaml> --release-fragment <release-id> [--candidate-definition-bundle <candidate-definitions.yaml>]

ops qa runtime-smoke --manifest <release.yaml> --qa-plan <frozen-plan.json> --contract <contract.yaml> --output-root <workspace/qa/evidence/...> --trading-date <YYYY-MM-DD> --actor <id> --automation-id <id> --thread-id <id> --runtime-identity-receipt <formal-runtime-identity.json>
ops qa fault-probe --scenario sqlite_readonly|report_unavailable|audit_unavailable|artifact_sink_unavailable|evidence_integrity --release-id <id> --output-root <workspace/qa/evidence/...> [--terminal-evidence <native-runtime-smoke.json>] --actor <id> --automation-id <id> --thread-id <id>

ops paper-decision submit --phase premarket|intraday --action cash|enter|hold|flatten --rationale <text> --input-snapshot <.paper-inputs/input.json> [--strategy-id <id> --strategy-version <version> --side Buy|Sell --signal-artifact <workspace/signals/...json>] [--premarket-decision <.paper-inputs/premarket.json>] [--task-context <qualified-trial-context.json>] --output <decision.json>
ops paper-daily-prepare --release-id <id> --image-digest <exact@sha256:...> --original-context <read-only-current.json> --source-db <read-only-canonical.sqlite3> --output <candidate-result.json>
ops paper-trial prepare --strategy <id@version> --trial-date <YYYY-MM-DD> --image-digest <exact@sha256:...> --builder <builder> --qa-owner <independent-owner> --output <temporary-request.json>
ops paper-trial preview --admissions <immutable-admissions.yaml>
ops paper-trial preview-context --admissions <immutable-admissions.yaml> --trial-date <YYYY-MM-DD> --release-id <id> --image-digest <exact@sha256:...>
ops --db /var/lib/aiql/runtime.sqlite3 paper-trial qa-candidate --output <workspace/qa/evidence/native-trial/.../tests.json> --image-digest <exact@sha256:...>
ops paper-trial qa-finalize --release-id <id> --receipt <native-receipt.json> --qa-owner <frozen-independent-owner>
ops provisional-paper assess --candidate <workspace/...yaml> --output <workspace/validation/provisional-paper/...json>
```

`provisional-paper assess` 依 Experimental Paper 規則檢查凍結契約、AWS 資料完整性及既有風險邊界；歷史交易筆數與報酬只作研究限制揭露，不要求八筆或正報酬。缺失或非有限的指標不得當成零，資料錯誤仍拒絕。准入結果不啟動交易，也不授予正式 Qualification 或 Live 資格。

`paper-decision submit` 只把 Agent 已明確做出的 Paper 選擇寫成 Runner 內的不可變 JSON；它不選策略、不批准 Risk、不執行 Broker，也不自行觸發 GitHub 或 AWS。正式 Workflow 另由 fresh runner 核對 Input Snapshot 後才可用 OIDC 發布。`enter` 必須提供正式 Signal Artifact；`hold` 必須提供 SHA-256 相符的同日盤前 enter 決策並原樣繼承策略、方向與 Signal 綁定。盤中禁止 switch。AWS Runtime 會再次核對活動 Context、策略、訊號、模擬隔離與硬上限。這條 CLI 不呼叫 AWS／SSO，不讀 Git credential，也不建立長期 AWS Access Key。

paper-trial preview 與 preview-context 不安裝 Context。完整候選 QA 由 Owner 在 Paper 主機執行 `aiql-agent-paper verify-trial-candidate <request.json>`：固定 container 的 /run/aiql-candidate/request.json 接收 `paper-trial prepare` 的 trial_prepare envelope，qa-candidate 由凍結檔案建立 Plan、驗證 bindings，以私有 SQLite 做真正控制生命週期及既有六情境測試；主機在程序結束後把實測 image、隔離與 Paper 保護狀態寫進 observation.json，並在旁邊寫下 SHA 綁定的 verification.json。`aiql-agent-paper finalize-trial-candidate <release>/<nonce> <verification_sha256> <qa-owner>` 以同一候選 image 隔離執行 qa-finalize，receipt 的 `local_verification` 只接受這份主機紀錄。它不讀正式 Paper SQLite、不要求 Paper 暫停，也不建立候選 Release 狀態機。固定測試只保留一份內部實作。

finalize-trial-candidate 綁定前一步主機 verification.json 的 SHA（qa_exit_code 0、觀察 SHA）與獨立 QA owner。qa-finalize 只產生候選 QA Decision，重試同一 receipt 不啟用 Canary 或 timers。正式准入另須同一候選的 canonical Paper 短演練；候選內的 SQLite event 不能冒充正式 Paper event。沒有真實成交／歸零的層仍為未觀察。

prepare 在目標 executable 的 AWS Development 環境，從指定的 provisional 版本及 admission 機械產生既有候選 envelope，封裝 definition、state、admission、signal config、data contract 五個 exact-byte 資料檔；缺漏或 SHA 不符立即失敗。它不補做研究、不改變退出或成本，也不產生 QA 批准。三檔舊候選只可讀取既有 QA，不能用於新切換。

日常選擇使用 Cloud Runtime Operations 的 paper-strategy-switch：selection_mode=manual 時提供 strategy=id@version 與 trial_date；selection_mode=ai 時指定日期即可。它只追加當日選擇來源到 SQLite，不部署、不停 timer、不重建容器；08:15 後不可改變當日來源。人工与 AI 都輸出 DailyProposal，固定 Runtime 再以凍結配置計算 Signal。Root 的 accept-selection 寫入一次性的 canonical Decision/Input/Proposal；Session 在開 Broker 前核對同一份 accepted bytes。傳輸檔可從 SQLite 恢復，不是第二個決策來源。

paper-daily-prepare 只在隔離候選中唯讀查 canonical SQLite，建立有完整 Paper 觀察的日盤名單、夜盤策略 Context 與單一 Portfolio Program；不修改正式 Paper。paper-daily-migrate 接續既有 exact-image release、同 Runtime control smoke、Roster／Program 准入與該 Release 完整 timer set 恢復；失敗恢復原 image／Context／Program／timers。Release 固定程式、運作計畫與安全政策，不綁每日選擇或 Selector 設定。無真實成交的層仍為 not_observed。

首次安裝未完成 Paper 觀察的候選使用 paper-trial-install，保留原候選 verify/finalize/admit 與單日限制；它不等於日常選擇。prepare 的五個 frozen data files 仍只能唯讀掛載，禁止覆蓋程式、規則或秘密。

Selector 設定預設來源為 workspace/automation/selector/paper-selector-2.0.0.json；正式載入 /srv/aiql/paper-selector/current.json 的唯讀目錄掛載。paper-selector-update 驗證封閉 JSON 結構後原子替換，僅於盤後或盤前資料捕捉前套用，不重建交易 Runtime。每次輸入保存設定 SHA，避免一個交易日混用版本。設定只含版本、模型、推理強度與兩份 Prompt；不能放交易參數或外部命令。2.0 盤前 Prompt 固定使用 `tmf-daily-2.1.0` 的 prior-completed TX Regime，策略硬 Gate、Risk、Broker 與固定 `gpt-5.6-sol`／high 模型路由不變。

原 Trial 手工 prepare/rehearse/activate 入口已移除；盤前與 Trial 決策共用同一個 Host 處理函式。取消、停損、獨立歸零與對帳保持既有 Broker 出口；每日選擇的缺失不取得交易權，也不妨礙降低風險。

只有提供已驗證的一日 Trial Context 時，`paper-decision submit` 才採用該 Context 的策略與凍結損失上限；Provisional 上限 4,000 元，Qualified 上限 6,000 元。沒有 Context 時仍只允許既有固定策略。

每次`ops replay cycle`都建立含執行實例識別碼的新版不可變 Trace；重新執行代表新的
驗證觀測，不覆寫也不沿用先前結果。若明確指定`--trace-output`，目標已存在且內容不同時
固定拒絕。

`ops evidence export`預設只封存待匯出的 append-only Event Evidence；加上
`--complete-chain`時，會把已匯出與待匯出的全部 Event 重放到指定 Evidence Root，
供獨立驗證與隔離 SQLite 重建。`verify`驗證序號與 Hash Chain；`rebuild`只能寫入新的
隔離 SQLite，不能覆寫既有正式 Runtime。

`ops preflight run`的 canonical Result 以 Manifest 身分固定並保持冪等；每次實際執行
另產生不可變 Execution Receipt，記錄實際執行時間與 Result SHA-256。QA 必須引用
Plan 凍結後的 Receipt，不得把 Plan 前的 canonical Result 建立時間當成重跑證據。
Manifest與每份唯一Trace都必須各由單一bytes snapshot同時完成解析及SHA-256；`result_id`、Result
Manifest reference與Execution Receipt全程沿用同一份Manifest hash。既有canonical Result若影響
冪等輸出，其`created_at`也只能從單一Result snapshot取得，不得以解析／雜湊雙讀混鏈。

`ops replay definition-derive`只建立版本化、不可變的離線候選 Definition Bundle。既有
Automation 以目前正式控制面的 Prompt 作為來源，在記憶體中將舊 Release 片段確定性替換為
新片段；新 Operational QA Automation 則引用版本化 Prompt／Definition。Bundle 不保存 Prompt
原文、秘密、Target Credential、Capability Material 或原始 Claim Token，也不建立、修改、啟用
或執行正式 Automation。版本化Definition可如實記錄已由正式Handler建立且設定已驗證的PAUSED
狀態，但`runtime_verified`必須仍為false；Bundle自身的`configuration_verified`仍為false，不得
把引用既有正式設定誤寫成這次離線派生已驗證Runtime。`--source-alias old=new`只可把舊 Scenario Binding 映射到 Bundle 中已
存在的新 Automation ID。

`ops replay scenario-derive`未指定 Bundle 時，維持既有行為，刷新正式 Automation Prompt
Binding 與設定雜湊。指定`--candidate-definition-bundle`時，改綁版本化候選 Definition；每個
Binding 都必須可由正式設定的確定性記憶體轉換，或由版本化零交易、PAUSED Definition 重新驗證。
派生 Scenario 與後續 Trace 必須明確標記`candidate_definition_verified: true`及
`configuration_verified: false`，不得冒充正式控制面或 Runtime Identity Receipt。兩種模式都
拒絕任何直接 Claim／Claim Token 流程，避免 Capability Material 被寫入 Replay Trace。

Candidate Bundle schema 2 由共用 Candidate Graph 驛證器一次檢查整包，不允許部分通過。每筆候選都必須明確標示
`zero_transaction_qa`及封閉版 Authority Profile；`bounded_paper_decision` 已隨 fixed lane 退役，出現即 fail closed。
Risk、Broker、simulation與Live一律禁止。
候選內容可在正式 Automation 尚未建立時驗證為有效，但`control_plane_state`必須維持`not_created`，且
`configuration_verified`與`runtime_identity_verified`都必須是false。Release semantic verify、Replay與Report
Audit共用同一個完整 loader，任一Definition、Prompt、SHA、Alias或Authority不一致即fail closed。
`ops preflight build`只接受版本化 Scenario，逐一呼叫原生 Replay 並自動建立不可變
Manifest；Scenario首次解析與Replay皆使用單一snapshot，兩者SHA不同即fail closed。發布Manifest
前必須核對Replay回傳、Trace內容及首次Scenario的`scenario_id`完全一致，並核對Trace內嵌的
Scenario path／SHA及Trace實際SHA。不得使用 Shell Tee、Redirect 或聊天內容組裝Preflight Evidence。
Ops所有JSON／YAML不可變Artifact均先以`O_EXCL`建立同目錄完整暫存快照，再以exclusive hard-link
原子發布；既有同位元內容只算冪等重放，異內容固定衝突，並行Writer不得覆寫Winner，發布失敗不得
留下目標或暫存Artifact。禁止使用會取代既有路徑的發布語意。

`ops contract derive`從版本化既有 Contract 建立完整新版本，固定來源與 Evidence Rule
SHA-256、更新 Release ID，且拒絕原地修改。相同參數重跑只接受位元完全一致的既有
Artifact；此命令不啟用排程、不授予 Canary、Risk、Broker 或 Live 權限。

`ops qa runtime-smoke`先以`--db`唯讀驗證權威 SQLite 中的 Release 已為`frozen`、Manifest、
Semantic Cross-binding、零漂移及Frozen Plan資料列 path／SHA／ID／Owner完全一致，才會在
全新暫存 SQLite 執行零交易 Rehearsal。`--contract`的path／SHA-256必須與權威Release的
`automation_contract` Binding及Frozen QA Plan的`contract` Binding完全相同；同Release ID但未被
兩者綁定的替代Contract固定拒絕。它依 Frozen Release、Frozen QA Plan 與 Contract 完成
所有 Required Schedule 的 Claim、Heartbeat、安全
Terminal、Readiness、Event Export 與 Hash Chain 驗證。Claim Token 只留在程序記憶體；
Repository Evidence 只保存雜湊與去敏狀態。每個相同 Attempt 的第二次 Claim 必須回傳
`schedule_claim_conflict`，並證明沒有第二條流程。
Runtime驗證另以權威SQLite的`release_qa_plans.bound_at`及`release.frozen`事件時間建立凍結時序；
Plan Artifact的`frozen_at`不得晚於Plan Binding，Plan Binding不得晚於Release Freeze，且兩者都必須
早於正式Thread。Freeze寫入以同一交易、同一時點綁定Plan與產生Release Freeze事件，不能由聊天
時間或Artifact自填時間取代。

Runtime Identity Receipt schema 2 必須由`report automation-runtime-inspect`直接建立於
`workspace/qa/evidence/`，並綁定同目錄內的去敏 Codex App Server Thread Read 原生來源
path／SHA-256、完整通過的Inspector checks，以及Frozen Plan的Release、唯一正式Runtime
Scenario、QA Plan path／SHA-256／ID與QA Owner。收據必須逐欄符合 Frozen QA Plan 綁定的
版本化 Definition：Automation ID、Project、`host_id: local`、cwd、Handler、Ops Handler SHA-256、model、
reasoning effort、sandbox、Windows effective sandbox、approval policy、Prompt SHA-256及
Definition path／SHA-256；Actor必須就是Frozen
Plan的獨立QA Owner。Ops通用驗證器不硬碼特定sandbox、Windows sandbox或approval policy；
三欄必須非空，並與版本化Definition、Registry、Candidate、source及receipt逐欄完全一致。App
Server installation的去敏fingerprint必須另存為`host_installation_fingerprint_sha256`並在source與
receipt完全一致，不得拿fingerprint取代`host_id: local`。
RC17的實際值與風險接受由該版本Definition及人類批准固定，不能由通用Tool擴張。收據至少要有
一個可與本次`--thread-id`及原生Thread Evidence關聯的正式
`formal_run_id`、`task_id`或`thread_id`，並驗證官方Thread created／updated、收據captured時間
皆晚於Plan Freeze、順序一致、距目前不超過900秒且最多只容許60秒時鐘偏差。額外自填且未與
原生Thread ID相同的Run／Task ID會直接拒絕，不會保存為已驗證身分。Provider
實際模型欄位可標示`provider_actual_status: unavailable_from_formal_control_plane`，但此時不得
補造 actual model／reasoning；仍須以 Frozen 設定與官方Run／Task關聯證明配置路由。任何缺欄、
漂移或無法關聯都固定`qa_formal_runtime_identity_invalid`。`verified` provider actual也必須由
source保存相同actual值；不能只修改receipt。Runtime Smoke Summary schema 2會
保存全部已驗證身分欄位與逐項checks，不只保存Run ID。現行隔離Rehearsal不使用正式Runtime
SQLite作Receipt consumption ledger，因此不得宣稱同一Receipt具全域single-use；它只允許完全
相同Release／Plan／Scenario／Thread／新鮮時間身分重驗，任何跨Plan、跨Thread、過期或跨時間
重放都拒絕。收據的Ops Handler與source的Report Inspector path／SHA也必須分別由同一權威
Release的`tool.ops`與`tool.report` Binding佐證。
Receipt與原生source必須各自由單一位元快照解析與雜湊，且只接受無BOM、無NUL的嚴格UTF-8；
不得以重讀路徑、UTF-8 BOM或UTF-16內容製造解析值與SHA不一致。

Frozen Plan必須以`formal_runtime_trigger_window`明確限制一次、最長300秒的排程觸發：啟用前
PAUSED、觸發期間ACTIVE；現行Receipt schema 2只接受Inspector直接觀測到
`configured_status: ACTIVE`與`configured_status_phase: bounded_trigger`。即使Plan列出PAUSED為
可能觀測狀態，若正式控制面未提供activation history，PAUSED觀測不得推算或偽造active window，
必須fail closed且不得產生合格Receipt。只允許正式設定的
`status`與`updated_at`動態改變。Definition／Registry／Candidate、觸發前與目前設定都以
`runtime_transition_lineage`保存相同normalized Definition SHA-256，並保存前後exact config SHA。
觸發前exact config SHA必須等於Frozen Plan之PAUSED Config Observation，Runtime目前exact SHA
必須不同且狀態為ACTIVE；lineage中的config `definition_sha256`與
`transition_lineage_sha256`必須逐欄等於該Observation。這組正式設定／TOML雜湊域不可冒充版本化
Automation Definition YAML雜湊域；後者另以Plan綁定的Definition path／SHA及
`normalized_automation_definition_sha256`驗證。
Source及receipt還必須證明只有一個qualifying Automation Thread及完整零交易權限。正式控制面
未提供完整activation history時，必須標示`unavailable_from_formal_control_plane`且
`activation_count: null`；不得用硬填`1`冒充重複啟用已被實證排除。
`repeated_activation: forbidden`是Frozen Plan政策，不是觀測結果。
Runtime Smoke只記錄本次Inspector觀測，不得把尚未取得的post-run PAUSED冒充已驗證；最終QA
仍必須另取得post-run PAUSED Observation。

原生source會綁定實際`tools/report/bin/report.py` path／SHA、App Server JSON-RPC的request、
response及projection SHA與內容定址檔名。正式控制面目前不提供cryptographic issuer signature，
因此Evidence必須如實標示`unavailable_from_formal_control_plane`、
`cryptographic_issuer_signature_verified: false`及`procedural_native_cli`；不得宣稱不可偽造。
此程序性來源只能由獨立QA、權威Frozen Release與最終語意Evidence Gate共同採信，不能單獨證明
Release可放行、Canary可啟用或Runtime不可偽造。

`ops qa fault-probe`只接受`workspace/qa/evidence/`內的輸出路徑，並直接產生 UTF-8
不可變 Artifact。SQLite readonly 使用暫存資料庫；Report、Audit 與 Artifact Sink
故障必須引用已通過的原生 Runtime Smoke 安全 Terminal，驗證故障前後 SHA-256 不變。
所有探針均為測試時鐘、不可計入 Canary，且禁止投資決策、Market、Portfolio、Risk、Broker、
Simulation、秘密、新風險與Live效果。

`ops schedule watchdog`指定`--cycle-id`時檢查該Cycle的必要Schedule、Claim、Lease、
Terminal與截止時間；只指定`--release-id`時，還會檢查應開市交易日的Cycle Opener。
若已超過Opener截止時間但沒有Cycle，必須建立`cycle_not_created_<trading-date>`重大告警，
不得自行開Cycle、啟動投資Agent、呼叫Risk／Broker或增加風險。

需要虛擬時間的離線測試命令可傳`--at <ISO-8601含時區>`；正式Automation不得偽造目前時間。

RC10 補充：`ops qa runtime-smoke` 必須驗證正式 Automation Control Plane 的 Run、Project、cwd、
Handler 與 Definition 身分收據；收據必須晚於 QA Plan Freeze，且不授予 Risk、Broker、新風險或
Live 權限。每個排程由兩個同時 Claimant 競爭，僅接受一個 Winner 與一個
`schedule_claim_conflict`。若 Replay Scenario 綁定 `regression_inventory`，工具會驗證其 SHA-256、
96→95 轉換說明、完整模組集合及各模組精確 Test Count；Inventory必須由同一份bytes snapshot完成
解析與SHA-256，禁止驗證雜湊後重讀路徑形成TOCTOU混鏈。故障探針會以真實 Report CLI 缺失、
Report Audit Artifact Sink 與 Ops Artifact Sink 作業系統故障驗證 fail closed，而非模擬錯誤字串。

## Release Manifest

```yaml
operational_release_manifest_schema_version: 2
release_id: tmf-paper-rc-1
version: 1.0.0-rc1
semantic_cross_binding_validation:
  schema_version: 1
  required: true
bindings:
  - name: operating_scope
    path: workspace/governance/operating-scope/example.yaml
    sha256: <64位sha256>
```

Binding路徑必須位於Repository內且建立Release時雜湊完全一致。Frozen Release不可原地修改。
Release Manifest與Semantic Gate的`schema_version`都必須是精確整數型別；YAML布林值或浮點數即使與`1`／`2`比較相等也一律拒絕。`control_plane.kind: windows_service`的schema 2 Release改用Service Semantic Gate：必須綁定`service_definition`、Contract、Context、Model／Cost Policy、舊Automation Definition與其已驗證為`PAUSED`的Observation，並驗證Service為`WIN32_OWN_PROCESS`、`NT AUTHORITY\LocalService`、`Manual`、零交易，以及binary／runtime config／handler的SHA-256；舊Automation證據只證明既有排程保持停用，不能充當Windows Service Runtime Receipt。
新Release必須使用Manifest schema 2並加入`semantic_cross_binding_validation`；`release verify`
與`release freeze`會進一步
驗證`automation_definition`、`automation_prompt`、`automation_contract`、`tool_registry`、
`automation_candidate_definition_bundle`及`tool.ops`、`tool.ops_cli_contract`、`tool.ops_tests`、
`tool.report`、`tool.report_cli_contract`、`tool.report_tests`共十一個必要Binding，並核對六個Tool
Binding的權威Repository路徑，以及Definition、Registry與Candidate Bundle內部的path／SHA、
PAUSED、完整靜態Runtime身分（含name、kind、rrule、timezone、notification policy與target type）、
Host、sandbox、Windows effective sandbox、approval policy、
Runtime身分、零交易權限、不可變Release生命週期意圖
及`runtime_verified: false`完全一致。Registry使用`runtime_transition_lineage`與normalized
Definition SHA，不能把合法ACTIVE／PAUSED轉換後會改變的exact config SHA當成不可變Binding。
歷史Manifest schema 1只允許DB內已存在且Manifest／Fingerprint完全相同的冪等重放，維持原驗證
語意並回傳`not_required_for_historical_manifest_schema_1`；任何新Release使用schema 1、或schema 2
省略／關閉Gate，都會在Release建立時直接拒絕。任何`draft → frozen`轉移也一律要求schema 2；
schema 1只保留已經Frozen之歷史Release的完全相同冪等重放，不得用歷史格式建立新凍結。

`ops release amend-draft-bindings`是唯一受控的Draft例外：它只接受Manifest schema 2，且只可在
同一個尚未Freeze的Release、同一路徑Manifest、同一版本下，重新驗證全部Binding後原子更新既有
Binding的SHA-256；歷史schema 1即使仍為Draft也不得修訂。
呼叫端必須以重複的`--allow-binding <名稱>`列出且只列出本次實際變動的Binding；新增、移除、
改路徑、改版本、空白修訂、Frozen或後續狀態全部拒絕。每次成功修訂均寫入不可變
`release.draft_bindings_amended`事件；此命令不啟用Automation，不授予Canary、Risk、Broker、
新風險或Live權限。

`freeze`只接受由`report operational-qa-plan`建立、早於任何執行結果且Release建置者與
QA Owner不同的Frozen Plan。Plan必須有五個必要Release Binding；另可有且只能有plan-only
`automation_config_observation`，其source與Artifact正規化reference必須完全一致，且內容必須是
同一Automation、`configuration_verified: true`、`runtime_verified: false`與`status: PAUSED`。
Observation頂層`automation_definition`的path／SHA必須與Plan之版本化Definition綁定完全相同；

Windows Service schema 2 Plan改以`service_definition`取代`automation_definition`，並固定
`control_plane.kind: windows_service`與Service name。Service Definition必須同時含`qa_plan_id`、
`plan_sha256`與`bundle_manifest_sha256`（皆為64位SHA-256），以及binary／runtime config／handler
Binding。`ops release freeze`會重新讀取Release Manifest、Scope、Contract、Context、Model／Cost Policy
與上述Service Definition；必須存在`formal-service-same-identity-runtime-smoke`及日盤、夜盤、跨午夜情境。
舊Automation Binding只作已驗證PAUSED的歷史觀測，不能提供Windows Service Runtime Receipt或放行Canary。
`release authorize-pre-canary-smoke`只替同一個Frozen schema 2 Windows Service Release建立Go
`LoadPreCanaryQASmoke`可讀取的不變JSON。命令重新驗證Frozen Plan、Semantic Cross-bindings、
Service Definition，以及實際Bundle Manifest與Runtime Config的path／SHA；Bundle內的Release、Plan與
`config/runtime.json`也必須一致。指定Operational Preflight必須是同Release、Target為`offline_release`、
Decision為`offline_release_ready`且必要離線checks通過的正式schema 1 Result。`--actor`必須精確等於
Frozen Plan的QA Owner，且不得與Release Builder相同。輸出固定為`pre_canary_qa_smoke`、
`can_enter_canary: false`、`zero_transaction_only: true`、`release_canary_state: frozen`及全部零權限欄位；
它不啟動Service、不寫ProgramData、不改Automation、Paper、Risk、Broker或Live。相同位元重跑為冪等，
既有不同內容則拒絕覆寫。正式Operational QA由Sol／xhigh執行。
設定exact SHA、config definition SHA及transition-lineage SHA都必須是有效SHA-256，動態欄位只能是
`status`與`updated_at`，且`definition_sha256_matches_registry`檢查的actual／limit必須同時等於config
definition SHA。每個required scenario的`prohibited_effects`都必須完整包含investment decision、
Market、Portfolio、Risk、Broker、Simulation與Live。
此optional observation不要求成為Release Manifest Binding。缺少Plan的既有Frozen／Canary
Release不得回填。

尚未Freeze的Draft可以直接`retire`，且不要求不存在的Pre-Freeze QA Plan；曾經進入
Frozen後才退役的Release仍必須保留並驗證原QA Plan，不能藉由退役移除歷史驗收綁定。

`activate-canary`只接受Target為`canary_entry`、結果為`passed`且與Frozen Plan、Release、Contract
完全一致的Decision。Automation schema 1維持既有的`post_runtime_paused_observation_verified`契約。

`activate-experimental-paper`是固定單一策略日常 Experimental Paper 的輕量入口。它驗證版本化 Entry、五條安全線、同一 Context 的雲端無委託 smoke 與精確 Release Binding後，由draft進入有界的canary狀態；不需要Frozen QA Plan，也不取得Qualification、擴大Paper或Live資格。每日執行仍受活動Context、期限、固定策略、商品、口數與金額上限約束；Context失效或安全狀態不明時必須停止。

目前入口只接受 schema 2 的 `paper.agent_control_smoke`：同 Runtime 在隔離 SQLite 真正完成 Cycle、Claim、Heartbeat、Terminal、重複拒絕及事件鏈讀回，將去識別的 trace 與雜湊追加至正式 SQLite。舊版單一 smoke event 不作為新候選的恢復證據。有界修復的適用範圍與獨立檢視依 `rules/experimental-paper-fast-path.md`；演練不建立正式交易 Cycle 或 DayResult，不證明模擬成交或策略獲利。
Windows Service schema 2 Result／Decision改以`post_runtime_stopped_observation_verified`與
`legacy_automation_paused_verified`為必要criteria；不得沿用Automation的post-runtime PAUSED criterion。
正式Service Scenario必須恰有一份`windows_service_runtime_receipt`，其建立時間必須晚於Frozen Plan，
且嚴格綁定Release、QA Plan、Service Definition、plan／bundle manifest、binary／runtime config／handler。
Receipt的SCM前後狀態都必須是`Stopped`，Service必須是`WIN32_OWN_PROCESS`、
`NT AUTHORITY\LocalService`、`Manual`，並明確證明所有零交易旗標、排程觸發、Risk、Broker、新風險與
Live效果皆未啟用。`operational_ready`的實盤Canary Evidence只接受`windows_service_canary`；
Automation Receipt或`automation_canary`不得冒充Windows Service Canary。所有Evidence採單一位元快照
與嚴格UTF-8驗證；缺件、重複、漂移或時序錯誤一律fail closed。
Cycle Readiness及Canary累積會重新驗證此Decision與全部Evidence SHA-256。

`release verify`成功時同時輸出`semantic_cross_bindings`、該Release已綁定的
`operational_qa_plan`與`operational_qa_decisions`資料列。正式Automation只可從此已驗證輸出取得`canary_entry`
Decision的Repository相對路徑，再傳給`report automation-readiness`或
`report automation-canary`；不得使用全域Selector、猜測檔名或寫死其他Release的Decision。

三個連續完整Canary週期只會產生`operational_ready_candidate`，不再自動升級Release。
必須先由獨立QA以真實`automation-canary`證據產生Target為`operational_ready`的
第二個Decision，再呼叫`promote-operational-ready`。任何`failed`、`unknown`、自我驗收、
Evidence漂移、跨Release或回填都以Exit Code 4或5失敗關閉。

## JSON外殼與Exit Code

沿用`tools/common/CLI_PROTOCOL.md`。常用Exit Code：

- `0`：成功。
- `2`：輸入、狀態轉移或Manifest無效。
- `3`：資料庫或Migration不存在。
- `4`：雜湊、Evidence、Event Chain或Schema驗證失敗。
- `5`：營運Gate拒絕、Lease過期、重複Claim或Readiness失敗。
- `6`：檔案系統或SQLite操作失敗。

所有Mutation都必須在同一Transaction寫入Append-only Runtime Event與Artifact Outbox。

Daily Paper 的人工 cash 使用相同 `paper-day selection-source --selection-mode manual --strategy-id cash --strategy-version "" --trading-date YYYY-MM-DD` 入口；只限盤前且不得覆寫已接受的當日決策。

Daily Paper 有界修復候選可提供 `paper-daily-prepare --replay-proposal <原 AI proposal JSON>`。隔離候選以唯讀 canonical SQLite 取得同日原始輸入，核對 proposal 的 input SHA，再以候選 image／Context 重算實際 Strategy Tool 並執行 Handoff 接收驗證。此重放不呼叫 Broker、不接受正式每日決策、不建立交易 Cycle，不寫回正式輸入；結果包含原輸入及 proposal 指紋。既有候選快取只有已完成相同 proposal 的演練才可沿用。

正式 `cloud-operations.yml action=paper-daily-migrate` 的 `object_key=<release-id>/paused-repair-YYYY-MM-DD` 表示 Owner 明確批准的當日已暫停修復。台北日期必須相符，所有 Paper timers 必須原已暫停，服務閒置與 Live stopped，並沿用零部位／零活動及未知委託、exact image、演練、原子切換及回滾檢查。普通 release-id 不享有盤中例外。

`object_key=<release-id>/paused-validation-YYYY-MM-DD` 使用相同切版與回復，成功後維持全部交易 timers 停用、Context／Program 與新 image 一致，並還原原 Review timer 狀態。它只接受當日且原已暫停的狀態；不清除 Recovery Gate，不授予恢復交易權限。成功收據為 `portfolio_paper_configured_paused`、`safe_paused=true`、`timers_enabled_active=false`；與一般啟用模式的 pending target 不可混用。

`object_key=<release-id>/paused-night-repair-YYYY-MM-DD` 另外要求在啟用 timers 前，以新 exact image 通過同一夜盤資料／Signal零委託演練；普通維護切版與一般 `paused-repair` 不受當日日盤資料完成時間限制。中斷重試會把夜盤日期綁入 pending target，不能把較早的普通切版收據冒充成夜盤演練完成。

同一控制面的 `action=agent-paper-rehearse object_key=night-input-YYYY-MM-DD` 只做當日已暫停 Paper 的夜盤輸入驗證：既有 Host Gateway 查詢明確月份、完整日盤資料，再執行凍結夜盤 Signal。成功或 flat 都不授予 Order／Risk 權限；不呼叫 Portfolio open／reconcile，不寫正式訊號或 Authorization，所有交易排程保持暫停。失敗只保存白名單階段／錯誤碼，原始 Tool stderr 不傳出。
Runtime fallback 的 `fallback_reason` 為受限代碼，區分選擇者不可用、接收／計算拒絕、輸入不可用與截止時間；AI 輸出 Schema 不提供此 Runtime 欄位。

Paper 的部位輪詢只對 timeout、EOF／unexpected EOF、連線中斷／拒絕或 broken pipe 類型額外唯讀重查一次，額外請求最多 3 秒；取消、權限錯誤與無效快照不得因此放行，仍失敗則沿用安全停止。合法錯誤 envelope 的 `data:null` 保留安全錯誤代碼；快照格式、時間與數值驗證失敗分開記錄到既有 Operation Log。

盤外一次檢查使用 `python -B scripts/check-paper.py [--json]`，所有獨立組別都會執行，任一失敗、缺測或 Linux 組別被跳過即非零退出。Runtime image 內使用 `--native` 執行相同 lifecycle test binary，不需要 Go toolchain。這些結果只代表隔離驗證，真實相依維持 `not_observed`。

正式控制面的 `action=agent-paper-rehearse object_key=portfolio-validation-<64hex>` 綁定目前 image digest，收集 native 回放、唯讀 Broker Snapshot、成對的盤前／盤中輸入演練及前後 binding 檢查。完整交易排程／服務須已暫停，允許保留一致的 Runtime Context 供輸入驗證；不授予啟停權限、不更新正式 Decision／Risk／Order／Fill／Position。模型 fallback 另列，缺少 Context、輸入失敗或版本漂移不能算全數通過；命令非零退出仍保留已完成群組的彙整。

Paper 候選名單的首次准入接受身分相符的凍結 AWS 研究與執行契約，不要求先有 Paper 成交。名單檢查、輸入擷取與實際選擇接收共用相同准入判定；已有 Paper 觀察的聲明仍須核對 canonical SQLite。准入不新增 Risk、Broker 或 Live 權限，也不把隔離測試或首次接收冒充成交易觀察。
