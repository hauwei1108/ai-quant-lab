# Ops CLI

Ops CLI 是AI Quant Lab唯一的SQLite營運協調介面。Agent不得直接下SQL。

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
ops release activate-canary --release-id <id> --preflight <result.json> --configuration-evidence <artifact> --qa-decision <canary-entry-decision.json>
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
```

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

`ops replay definition-derive`只建立版本化、不可變的離線候選 Definition Bundle。既有
Automation 以目前正式控制面的 Prompt 作為來源，在記憶體中將舊 Release 片段確定性替換為
新片段；新 Operational QA Automation 則引用版本化 Prompt／Definition。Bundle 不保存 Prompt
原文、秘密、Target Credential、Capability Material 或原始 Claim Token，也不建立、修改、啟用
或執行正式 Automation。`--source-alias old=new`只可把舊 Scenario Binding 映射到 Bundle 中已
存在的新 Automation ID。

`ops replay scenario-derive`未指定 Bundle 時，維持既有行為，刷新正式 Automation Prompt
Binding 與設定雜湊。指定`--candidate-definition-bundle`時，改綁版本化候選 Definition；每個
Binding 都必須可由正式設定的確定性記憶體轉換，或由版本化零交易、PAUSED Definition 重新驗證。
派生 Scenario 與後續 Trace 必須明確標記`candidate_definition_verified: true`及
`configuration_verified: false`，不得冒充正式控制面或 Runtime Identity Receipt。兩種模式都
拒絕任何直接 Claim／Claim Token 流程，避免 Capability Material 被寫入 Replay Trace。
`ops preflight build`只接受版本化 Scenario，逐一呼叫原生 Replay 並自動建立不可變
Manifest；不得使用 Shell Tee、Redirect 或聊天內容組裝 Preflight Evidence。

`ops contract derive`從版本化既有 Contract 建立完整新版本，固定來源與 Evidence Rule
SHA-256、更新 Release ID，且拒絕原地修改。相同參數重跑只接受位元完全一致的既有
Artifact；此命令不啟用排程、不授予 Canary、Risk、Broker 或 Live 權限。

`ops qa runtime-smoke`只在全新暫存 SQLite 執行零交易 Rehearsal，依 Frozen Release、
Frozen QA Plan 與 Contract 完成所有 Required Schedule 的 Claim、Heartbeat、安全
Terminal、Readiness、Event Export 與 Hash Chain 驗證。Claim Token 只留在程序記憶體；
Repository Evidence 只保存雜湊與去敏狀態。每個相同 Attempt 的第二次 Claim 必須回傳
`schedule_claim_conflict`，並證明沒有第二條流程。

`ops qa fault-probe`只接受`workspace/qa/evidence/`內的輸出路徑，並直接產生 UTF-8
不可變 Artifact。SQLite readonly 使用暫存資料庫；Report、Audit 與 Artifact Sink
故障必須引用已通過的原生 Runtime Smoke 安全 Terminal，驗證故障前後 SHA-256 不變。
所有探針均為測試時鐘、不可計入 Canary，且禁止投資決策、Risk、Broker、秘密與新風險。

`ops schedule watchdog`指定`--cycle-id`時檢查該Cycle的必要Schedule、Claim、Lease、
Terminal與截止時間；只指定`--release-id`時，還會檢查應開市交易日的Cycle Opener。
若已超過Opener截止時間但沒有Cycle，必須建立`cycle_not_created_<trading-date>`重大告警，
不得自行開Cycle、啟動投資Agent、呼叫Risk／Broker或增加風險。

需要虛擬時間的離線測試命令可傳`--at <ISO-8601含時區>`；正式Automation不得偽造目前時間。

RC10 補充：`ops qa runtime-smoke` 必須驗證正式 Automation Control Plane 的 Run、Project、cwd、
Handler 與 Definition 身分收據；收據必須晚於 QA Plan Freeze，且不授予 Risk、Broker、新風險或
Live 權限。每個排程由兩個同時 Claimant 競爭，僅接受一個 Winner 與一個
`schedule_claim_conflict`。若 Replay Scenario 綁定 `regression_inventory`，工具會驗證其 SHA-256、
96→95 轉換說明、完整模組集合及各模組精確 Test Count。故障探針會以真實 Report CLI 缺失、
Report Audit Artifact Sink 與 Ops Artifact Sink 作業系統故障驗證 fail closed，而非模擬錯誤字串。

## Release Manifest

```yaml
operational_release_manifest_schema_version: 1
release_id: tmf-paper-rc-1
version: 1.0.0-rc1
bindings:
  - name: operating_scope
    path: workspace/governance/operating-scope/example.yaml
    sha256: <64位sha256>
```

Binding路徑必須位於Repository內且建立Release時雜湊完全一致。Frozen Release不可原地修改。

`ops release amend-draft-bindings`是唯一受控的Draft例外：它只可在同一個尚未Freeze的
Release、同一路徑Manifest、同一版本下，重新驗證全部Binding後原子更新既有Binding的SHA-256。
呼叫端必須以重複的`--allow-binding <名稱>`列出且只列出本次實際變動的Binding；新增、移除、
改路徑、改版本、空白修訂、Frozen或後續狀態全部拒絕。每次成功修訂均寫入不可變
`release.draft_bindings_amended`事件；此命令不啟用Automation，不授予Canary、Risk、Broker、
新風險或Live權限。

`freeze`只接受由`report operational-qa-plan`建立、早於任何執行結果且Release建置者與
QA Owner不同的Frozen Plan。缺少Plan的既有Frozen／Canary Release不得回填。

尚未Freeze的Draft可以直接`retire`，且不要求不存在的Pre-Freeze QA Plan；曾經進入
Frozen後才退役的Release仍必須保留並驗證原QA Plan，不能藉由退役移除歷史驗收綁定。

`activate-canary`只接受由`report operational-qa`建立、Target為`canary_entry`、
結果為`passed`且與Frozen Plan、Release、Contract完全一致的Decision。
Cycle Readiness及Canary累積會重新驗證此Decision與全部Evidence SHA-256。

`release verify`成功時同時輸出該Release已綁定的`operational_qa_plan`與
`operational_qa_decisions`資料列。正式Automation只可從此已驗證輸出取得`canary_entry`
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
