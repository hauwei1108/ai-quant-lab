---
name: platform-plan-execution
description: 以 development、milestone_verification、operational_release 三階段執行 AI Quant Lab 平台變更；將 Sol 規劃與非 Sol 執行分離，並依風險選擇輕量Receipt或嚴格Handoff／Release Gate。
---

# Platform Plan Execution Skill

## 目的

將平台任務拆成可驗證的 Plan、凍結的 Execution Envelope、子 Thread 執行與主 Thread 驗證，並依`rules/platform-development-verification-stages.md`避免在每個局部步驟重跑營運發布級Gate。Skill 是程序與檢查表，不授予 Agent 新權限，也不能取代人類 Decision、Architecture Scope、Risk Tool、Broker Tool 或 Release Gate。

## 必讀

1. `AGENTS.md`
2. `rules/README.md`
3. `rules/human-decision-and-implementation-choice.md`
4. `rules/decision-change-control.md`
5. `workflows/platform/plan-to-execution-model-separation.md`
6. `workspace/context/active-task.yaml` 及其鏡像 `workspace/context/current-task.yaml`
7. 活動 Model Routing Policy 與 AI Cost Policy
8. 相關 Architecture Scope、Decision、CLI Contract 與既有 Handoff

## 驗證階段

- `development`：已批准Plan內的局部實作，只做目標編譯／單元／契約測試、格式、diff與範圍漂移檢查。可用外部Development Receipt回報，不建立每個child的Repository Handoff、Parent Report、Audit或Impact Scan。
- `milestone_verification`：集中執行完整測試、vet、Contract parity、嚴格fan-in、Audit、Review、Impact Rescan及Git同步。
- `operational_release`：在Milestone之外完整執行Preflight、正式Runtime、Operational QA、Session E2E、Risk、Broker與Live Gate。

下文所有嚴格Handoff、Expected Binding、`ExpectedFanoutBatchID`、fan-in Receipt與完整Audit要求，只適用於`milestone_verification`、`operational_release`，或Frozen Plan明確標示的高風險跨Thread交接；不得反向擴張到一般Development子任務。

## Model 與角色規則

- `platform-planner` 使用活動 `governance_review_agent` 路由，現行為 `gpt-5.6-sol`／high；只做規劃、比較、風險揭露與 Plan 草稿。
- `platform-implementation` 使用 Plan 明確指定的已註冊執行 Model；現行預設為 `gpt-5.6-terra`／medium。
- `Luna` 已由人類批准的versioned Plan-bound Model Policy之`platform_implementation_bounded`正式註冊，只能執行凍結Plan內契約固定、路徑有界的模組；共享Seam、Runtime、部署、Broker、Risk與遷移切換使用`platform_implementation_integrated`的Terra路由。Plan-bound Policy不得切換或覆寫投資營運的活動Selector。
- Model 輸出永遠是 Recommendation 或執行結果；不得自行取得 Architecture、投資、Risk、Broker 或 Live 權限。

## Connector Surface／Host Binding

- Connector 能力必須以 `execution_surface`、`host_id`、`project_id`、`working_directory` 與本輪實際 Tool inventory 的精確 Handler 交集判定。
- Plan 必須列出 `required_connectors`，例如 `codex_app.automation_update`；不得把「遠端連到 Windows Desktop」或 Repository 可讀取誤當成 Handler 已掛載。
- `connector_preflight` 必須在執行前 live 驗證本輪 Handler、Host、Project、工作目錄與 Thread 權限。歷史 transcript、TOML 或先前成功紀錄只能是 Fact，不能代替本輪授權。
- 既有 Thread 只有在 idle、沒有 active Heartbeat、Project／工作目錄一致且 Scope 相容時才可重用；否則使用新的 Plan-bound 子 Thread。重用 preflight 必須分別保存 `previous_handoff_status` 與 `previous_parent_fan_in_status`：前者是封存 Handoff 終態，後者是父 Thread fan-in 收件結果，兩者不可混為單一「前次任務狀態」。
- Mobile Surface 不被絕對禁止，但不得推定繼承 Windows Host Connector。Preflight 失敗時使用 `handler_unavailable_failed_closed` 或 `blocked`；不得用手動 TOML、聊天文字或未核准設定繞過正式控制面。

## 主 Thread 規則

新架構或里程碑的主 Thread 必須產生 `workspace/plans/<plan>.yaml`，且在 Freeze 前完成；同一Frozen Plan內的Development步驟直接引用，不建立重複Plan：

- Fact、Existing Contract、Recommendation、Human Decision 分類。
- `implementation_choices` inventory 與每項 decision source。
- 允許／禁止路徑、Non-goals、契約雜湊與驗收測試。
- 子任務依賴、平行化條件與 blocking edges。
- 若工作依賴 Connector，`execution_surface`、`host_id`、`project_id`、`working_directory`、`required_connectors`、Preflight 狀態與 Thread 重用政策。
- 人類決策、第一次 Impact Scan 與 `confirmation_status: confirmed`。
- `orchestration_mode`、`max_parallel_children`與`fanout_batch_id`；前兩者必須由 Frozen Plan 綁定，後者必須可將同批次子任務唯一關聯。
- 每個子任務的`write_set`、`shared_contract_refs`、`shared_registry_refs`、`shared_template_refs`、依賴與 Parent Report 傳遞方式。

## 子 Thread 型態與完成回報

Development子任務使用`workspace/templates/platform-development-receipt.yaml`的輕量Receipt，至少回傳`task_id`、`status`、`changed_paths`、`targeted_tests`、`blockers`與`next_step`；父Thread重新讀取變更並重跑目標測試。以下Repository Handoff與Parent Report規則只適用於嚴格交接階段。

- `Native Subagent`適用於同一父工作項目、同一 Host／Project、範圍有界且父 Thread必須自動收到結果的工作。子任務達到終態時，必須透過原生終局 return／notification 回傳 Parent Report。
- `Standalone Thread`適用於跨 Host、跨 Project、不同 execution surface 或長期獨立工作。它不可以假設有自動 callback；必須由子 Thread以正式訊息回報，或由父 Thread polling後留下明確 acknowledgement。
- 無論型態為何，Repository Handoff都是可稽核的正式交接證據。Parent Report只負責終態通知與摘要，不能取代 Handoff、測試、Audit或父 Thread驗收。
- Handoff由子 Thread擁有：一經提交即封存，不得由子或父 Thread回寫、補寫SHA-256或填入acknowledgement。需要更正時，必須建立新的Handoff，填入`supersedes`（path、SHA-256與原因），不得修改舊檔。
- Parent Report是封存後的外部傳遞資料，必須直接帶有`task_id`、`status`、`terminal_status`、`child_thread_id`、`fanout_batch_id`、`changed_paths`、`changed_files_sha256`、`tests`、`blockers`、`handoff_path`、`handoff_sha256`、`commit_sha`、`remote_sha`與`next_step`。父Thread必須為每個child建立`ExpectedParentReportBinding`，精確綁定task、child、batch、Handoff status/path/SHA；不得使用沒有Repository與expected binding的弱驗證入口。
- 父層acknowledgement與fan-in結果只能寫入父 Thread產生的Decision Impact Rescan；它必須引用封存Handoff的path與SHA-256，不能回寫Handoff或Frozen Plan。
- `complete`只代表該子任務完成。只有父 Thread在 fan-in重新驗證全部 Handoff與聚合測試後，才可以宣稱批次或總工作完成。

主 Thread 不得在子 Thread 執行期間口頭擴張 Plan；任何改變必須建立新 Plan 版本並重新 Freeze。

## 子 Thread 規則

子 Thread 開始前必須取得不可變 Execution Envelope。執行時：

1. 重新驗證 Plan、Scope、Skill、Model、Connector Surface／Host／Project／`working_directory`、Required Handler、允許路徑與 Contract SHA-256。
2. 若重用既有 Thread，驗證其 idle、無 active Heartbeat、Project／工作目錄一致且 Scope 相容；任一條件不明即不得重用。
3. 只修改 Envelope 授權的 Module 與檔案。
4. 只執行已指定的 Skill 與測試命令。
5. 發現契約、架構、Model、權限、Connector 或範圍變更時立即停止。
6. Development使用`workspace/templates/platform-development-receipt.yaml`回報；嚴格交接使用`workspace/templates/platform-execution-handoff.md`，不以聊天摘要代替所選契約。
7. 嚴格交接對每個`complete`、`blocked`、`needs_scope_change`或`needs_verification`終態產生Plan綁定的Parent Report，直接包含模板定義的全部required fields（包括`status`）；`complete`只能附全數`passed`的tests且blockers為空，其餘終態必須附blocker或`failed`／`not_run`證據。Development只需Receipt欄位。exact replay僅使用test-only stdin JSON envelope（`report`、`expected_binding`、`repository_root`），不得以環境變數傳遞治理狀態。

子 Thread 不得修改 Plan、Scope、Policy、Registry、歷史 Evidence 或自己的驗收結論來排除失敗。

## Fan-out 與 fan-in 閘門

Development仍須由父Thread確認依賴、write set與共享Contract沒有衝突，但不建立完整fan-in Evidence。以下可執行Gate用於里程碑、營運發布或Plan指定的嚴格交接。

父 Thread在建立子任務前必須進入`FANOUT_PREFLIGHT`，逐一確認：

1. 每個依賴都已由父 Thread驗證，而非只有子 Thread口頭宣稱完成。
2. 同批次寫入任務的`write_set`沒有相同路徑或祖先／子孫component重疊；不得以原始字串前綴判定。
3. 同批次沒有同時寫入相同`shared_contract_refs`、`shared_registry_refs`或`shared_template_refs`。發現共享資源時必須序列化，不能用合併承諾取代鎖定。
4. `max_parallel_children`只限制該 Frozen Plan的批次；目前唯讀 discovery的治理預設上限為2，這是 Plan記錄，不是全域 Codex容量或設定。
5. 每個子任務都已有可用的 Parent Report transport。transport不明時 fail closed。

狀態依序為`FANOUT_PREFLIGHT → CHILD_EXECUTING → CHILD_REPORTING → FANIN_VERIFYING`。fan-out只驗證依賴、transport、`max_parallel_children`、write set與共享參照；終態Handoff／Parent Report數量與綁定只在fan-in驗證。任一條件不符即維持／回到`BLOCKED`。

### Write set路徑正規化契約

每一個write set path都必須先轉成`canonical_repository_relative_component_path`；任何一項無法確定即`blocked`。此契約適用Windows：

1. 拒絕空字串、絕對路徑、磁碟代號、UNC／裝置路徑與任何解析後不在Repository內的路徑。
2. 將`/`與`\\`視為分隔符，解析`.`、`..`與尾端分隔符；以Repository的實際根目錄組成候選路徑。候選路徑離開Repository時拒絕。
3. 對候選路徑與其每一個既有祖先解析symlink或junction；不存在的尾端只可接在「最近既有祖先」的已解析實體路徑下。若任何實體解析失敗、祖先未知或實體路徑離開Repository實體根目錄，拒絕。
4. 以Windows `OrdinalIgnoreCase`比較實體Repository根目錄與候選路徑，輸出以`/`分隔、無空component、無`.`或`..`的Repository-relative component序列。
5. 兩個正規化結果只有在component完全相等，或其中一者是另一者的完整component祖先時才衝突；例如`a/b`與`a/b/c`衝突，`a/b`與`a/beta`不衝突。

當Frozen Plan包含可執行編排Gate時，父Thread必須使用`internal/orchestration`的public seams：`CanonicalRepositoryPath`、`DetectWriteSetConflicts`、`DecodeAndValidateParentReport`、`EvaluateFanOutPreflight`與`EvaluateFanInVerification`。正式filesystem adapter為`OSResolver`（`os.Lstat`與`filepath.EvalSymlinks`）；測試可注入Resolver。symlink、junction、最近既有祖先、ADS colon或實體路徑任一未知均為`blocked`。`DecodeAndValidateParentReport`必須接受完整expected binding，拒絕unknown／trailing JSON及任何未預先canonical化的Report path，且只回傳lowercase slash repository-relative path。

fan-in只由父 Thread執行：等待所有子任務終態、重新讀取每份封存Handoff與外部Parent Report、執行正規化後的衝突檢查與 aggregate tests，並在適用的Impact Rescan寫入acknowledgement與fan-in結果。子 Thread不得驗收自己或其他子任務，也不得宣稱整批完成。

## Handoff 最低內容

Handoff schema v2必須包含：`plan_id`、`task_id`、父／子 Thread ID、`fanout_batch_id`、唯一的頂層`status`、實際 Model、Skill、Execution Surface、Host／Project／`working_directory`、Required Connector、Preflight 與 Thread 重用結果、完成與未完成檔案、測試結果、非Handoff變更檔的SHA-256、範圍偏差、阻塞原因及接收者下一步。

Handoff不得包含自身SHA-256、父層acknowledgement、fan-in結果或可變的Parent Report結果；它只能列出外部Parent Report的required fields與transport契約。Native Subagent以終局 return／notification傳遞該外部Report；Standalone Thread以明確訊息或父 Thread polling acknowledgement傳遞。封存後的Handoff SHA-256由外部Report傳遞。

## 驗證與收尾

### 批次層級嚴格契約

可執行 fan-in 必須以 `FanInVerification.ExpectedFanoutBatchID` 固定唯一批次；每個 `ExpectedChildEvidence` 與每份 External Parent Report 的 `fanout_batch_id` 都必須精確相等，跨批次資料一律 fail closed。`workspace/templates/platform-parent-report.yaml` 的 Draft 2020-12 `pattern`／conditional 與 `DecodeAndValidateParentReport` 必須用同一 payload matrix 驗證；`Draft202012Validator` test-only executable extension 必須執行 expected binding、canonical resolver、commit/remote equality 與 digest 雙射。required array 不得為 `null`，僅 non-complete no-change Report 可依契約使用空陣列。

Development由主Thread重新讀取實際檔案並執行目標測試。Milestone Verification才集中執行完整相關測試、YAML／JSON驗證、Contract Baseline、`report audit`、Review與第二次Decision Impact Scan。涉及Automation、Paper、Live、Risk、Broker、部署或Release時，另依既有Operational Preflight與獨立QA Workflow；本Skill不得縮減那些Gate。
