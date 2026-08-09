# 平台規劃至子 Thread 執行 Workflow

## 目的

將平台架構規劃與實際程式執行拆成可驗證的階段：主 Thread 負責規劃、決策整理與 Plan Freeze；子 Thread 只執行已凍結的 Plan；依`rules/platform-development-verification-stages.md`在Development做目標驗證、Milestone集中完整驗證、Operational Release執行營運Gate。

Thread 是上下文與執行紀錄的容器，不是決策來源。正式決策來源是 Decision、Architecture Scope、凍結的 Platform Plan 與不可變 Handoff。

## 適用範圍

適用於平台重構、Go／Python 遷移、Tool、Workflow、Agent、Skill、CLI 契約、Module／Interface／Seam／Adapter、部署或測試架構變更。

若只是在已確認語言、Runtime、契約與權限邊界內做局部且可快速回復的 `implementation_detail`，可留在同一 Thread；仍須遵守版本控制與測試規則。

同一Frozen Plan內的Development子任務不重建Plan、Decision、Scope、Repository Handoff、嚴格Parent Report、Audit或Impact Scan；它們使用`workspace/templates/platform-development-receipt.yaml`，由父Thread重新讀取變更與目標測試。以下完整Handoff、Expected Binding與fan-in契約只在Milestone Verification、Operational Release或Plan明確指定的高風險交接適用。

Development Fast Path 採單輪節奏：一個小型批次最多兩個開發子任務、預設一個主要實作者；Terra 對共享 Seam／Runtime 工作同時負責實作與目標測試，Luna 只承接 write set 分離的 Oracle／Golden、有界模組或里程碑 Review。父 Thread只做一次 fan-in；一般修正退回原子任務一次，仍未通過就停止並升級，不建立多輪 review／remediation Agent 鏈。治理定稿、完整測試、雙軸 Review、Audit與Git同步累積到Milestone一次執行。

## 角色與 Model 路由

| 階段 | Agent | Model | 權限與責任 |
| --- | --- | --- | --- |
| 規劃 | `platform-planner` | 活動 Policy 的 `governance_review_agent`，目前為 `gpt-5.6-sol`／high | 讀取、分析、提出方案、建立 Plan；不得直接固定未批准的實作選擇或修改程式 |
| 執行（整合／高風險） | `platform-implementation` | 活動或Plan-bound Policy的`platform_implementation_integrated`，目前 `gpt-5.6-terra`／high | 修改共享Seam、Runtime、部署、Broker、Risk或遷移切換；不得改 Plan、Scope、Model、契約或權限 |
| 執行（有界模組） | `platform-implementation` | 活動或Plan-bound Policy的`platform_implementation_bounded`，目前 `gpt-5.6-luna`／medium | 只修改凍結範圍內的有界模組與測試；不得修改共享Contract或擴張範圍 |
| 驗證 | 主 Thread 的確定性 CLI／測試；必要時 `review_agent` 或獨立 Operational QA | 依活動 Model Routing Policy | 驗證契約、測試、雜湊、Audit 與 Release Gate；修復者不得擔任自己的獨立 QA |

`Luna` 只可透過活動Policy或經人類批准且由Frozen Plan綁定SHA-256的versioned Policy之`platform_implementation_bounded`路由使用；不得把它當成Terra的隱藏別名，也不得指派共享Seam、Runtime、部署、Broker、Risk或遷移切換。Plan-bound Policy不得切換投資營運活動Selector；整合型任務必須使用`platform_implementation_integrated`的Terra路由。

## Connector Surface／Host Binding

Connector 能力不是由 Thread 是否「遠端連到 Desktop」單獨決定，而是下列條件的交集：

`execution_surface`、`host_id`、`project_id`、工作目錄與本輪實際暴露的精確 Handler／Tool 名稱。

固定使用下列語意：

- `execution_surface`：`mobile_direct`、`desktop_windows`、`remote_windows`、`cloud` 或 `unknown`。
- `host_id`、`project_id` 與工作目錄是可觀測 Fact，不是授權本身。
- `required_connectors` 必須列出精確 Handler，例如 `codex_app.automation_update`，不得只寫「Automation Connector」。
- `connector_preflight` 是執行前對本輪 Tool inventory、Host、Project、工作目錄與 Thread 權限的 live 檢查。
- `thread_reuse` 只有在既有 Thread idle、沒有 active Heartbeat、Project／工作目錄一致且範圍相容時才允許。

遠端執行 Host 可以提供 Repository、Skill 與工作目錄，但不保證每個 Thread 都轉發相同的 Control Plane Handler。既有 Thread 曾成功執行某 Handler 的歷史紀錄只能作為 Fact，不得當成本輪 Connector 授權或 live availability 的替代證據。

因此，依賴 Connector 的工作優先使用已通過 Preflight 的 `desktop_windows` 或 `remote_windows` Surface；`mobile_direct` 不被絕對禁止，但不得推定繼承 Windows Host 的 Connector。Preflight 未通過時必須 fail closed，不能改用未核准的 TOML、手動設定或聊天文字繞過正式控制面。

目前治理擴充的 Plan 版本為 `workspace/plans/platform-plan-to-execution-model-separation-1.1.0.yaml`。

## 子 Thread型態、回報與批次並行

- `Native Subagent`：同一父工作項目、同一 Host／Project且父 Thread需要自動收斂結果時優先使用。其終局 return／notification是 Parent Report的傳遞方式。
- `Standalone Thread`：跨 Host、跨 Project、不同 execution surface或長期獨立工作時使用。它沒有可推定的自動 callback；子 Thread必須以正式訊息回報，或父 Thread必須 polling並留下 acknowledgement。
- `Repository Handoff`是正式可稽核證據；Parent Report只是終態通知與摘要，不能取代 Handoff、確定性驗證或父 Thread驗收。
- Handoff是子Thread封存證據：提交後任何人不得回寫。更正必須建立含`supersedes` path、SHA-256與原因的新Handoff。Parent Report在封存後於外部回傳Handoff SHA-256；父層acknowledgement與fan-in result只寫入Decision Impact Rescan。
- `Fan-out Batch`是同一 Frozen Plan中可安全並行的一組子任務。Frozen Plan必須固定`orchestration_mode`、`max_parallel_children`、`fanout_batch_id`、每個 child的`write_set`與共享 contract／registry／template references。
- 每個`complete`、`blocked`、`needs_scope_change`及`needs_verification`終態都必須附帶 Parent Report。少一份終態報告只在fan-in fail closed；fan-out只驗證可用transport。

## 狀態機

```text
DEVELOPMENT_FAST_PATH
  INTAKE → PLAN_SCOPE_CHECK → IMPLEMENTING → TARGETED_VERIFY → DEVELOPMENT_RECEIPT
  → 返回同一開發批次，或升級至 MILESTONE_VERIFYING

MILESTONE／OPERATIONAL_STRICT_PATH
INTAKE
  → PLAN_DRAFT
  → HUMAN_DECISION_REQUIRED
  → PLAN_FROZEN
  → FANOUT_PREFLIGHT
  → CHILD_EXECUTING
  → CHILD_REPORTING
  → FANIN_VERIFYING
  → VERIFYING
  → [CONDITIONAL_REVIEW]
  → RELEASE_READY
  → COMPLETE

任何階段發現範圍漂移、未授權實作選擇、契約不一致或必要證據缺失
  → BLOCKED／RETURN_TO_PLANNER
```

## 步驟

### 1. INTAKE：建立工作項目

1. 讀取 `rules/README.md`、`rules/human-decision-and-implementation-choice.md`、適用的 Architecture Scope、Model Routing Policy、Cost Policy 與指定 Workflow。
2. 建立唯一 `work_item_id`，記錄主 Thread、任務目標、非目標、目前 Fact 與既有外部契約。
3. 判斷是否涉及語言、Runtime、資料庫、Framework、部署、Module／Interface／Seam／Adapter、遷移策略、模型或權限；涉及即不得直接進入執行。

### 2. PLAN_DRAFT：Sol 主 Thread 規劃

`platform-planner` 使用 `skills/platform-plan-execution/SKILL.md`、`codebase-design` 與需要時的 `domain-modeling`，產出 `workspace/plans/` 下的 Platform Plan。

Plan 必須包含：

- `implementation_choices`：目前狀態、候選方案、建議、選定狀態、決策來源與未包含範圍。
- `scope`：允許的 Module、檔案路徑、外部契約、禁止修改區域與 Non-goals。
- `child_tasks`：每個子 Thread 的責任、依賴、Skill、Model、Execution Surface、Host、Project、工作目錄、必要 Connector、允許路徑、測試與輸出。
- `verification`：契約、測試、雜湊、Audit、必要 Review 與適用 Release Gate。

若工作依賴 Connector，Plan 也必須固定 `execution_surface`、`host_id`、`project_id`、`required_connectors`、Connector Preflight 狀態與 Thread 重用政策。

Sol 的輸出在此階段只能是 `recommendation`；不得將它自己的偏好寫成 `human_decision`。

### 3. HUMAN_DECISION_REQUIRED：人類決策閘門

使用者必須對會固定方向的項目明確選擇，至少包括：

- 目標語言與適用 Module 範圍。
- 是否保留外部 CLI／Evidence Contract。
- Migration、雙跑、相容層、回滾與刪除舊 Implementation 的策略。
- 執行 Model 的正式路由；未註冊的 `Luna` 不可用沉默推定啟用。
- Connector Surface、Host／Project 綁定、必要 Handler 與既有 Thread 重用條件。

新架構或里程碑完成後建立或更新Decision、Architecture Scope與第一次Decision Impact Scan。同一Frozen Plan內的Development局部步驟只驗證引用與範圍。仍有`pending_human_decision`時，可以做比較與原型，但不得Freeze或啟動固定方向的子Thread。

### 4. PLAN_FROZEN：凍結主 Thread 的執行契約

只有以下條件全部成立，Plan 才能變為 `frozen`：

1. `confirmation_status: confirmed`。
2. `pending_human_decisions: []`，除非該項明確標記為本次 Non-goal。
3. 每個 implementation choice 有合法來源或被證明是局部 `implementation_detail`。
4. 外部契約、允許／禁止路徑、測試與驗收標準已固定。
5. Plan、Scope、Decision、相關 Skill 與 Policy 的 SHA-256 已記錄。
6. 已完成第一次 Decision Impact Scan，未處理項目為零。

Freeze 後，主 Thread 不得在子 Thread 執行期間口頭追加範圍；任何變更都必須回到 `PLAN_DRAFT`，產生新版本並以 `supersedes` 關聯。

### 5. CHILD_EXECUTING：建立子 Thread 執行

每個子 Thread 必須收到一份不可變 Execution Envelope，至少包含：

`plan_id`、`plan_sha256`、`scope_id`、`parent_thread_id`、`child_thread_id`、`task_id`、`agent_role`、`model`、`skill_refs`、`execution_surface`、`host_id`、`project_id`、`working_directory`、`required_connectors`、`connector_preflight`、`thread_reuse`、`orchestration_mode`、`fanout_batch_id`、`write_set`、`shared_contract_refs`、`shared_registry_refs`、`shared_template_refs`、`parent_report`、`allowed_paths`、`forbidden_changes`、`contract_refs`、`test_commands`、`stop_conditions`。

#### Connector Preflight 與 Thread 重用

子 Thread 開始前必須重新確認：

1. 本輪可呼叫的 Tool inventory 含所有 `required_connectors`，且 Handler 模式符合任務需求。
2. `execution_surface`、`host_id`、`project_id`、`working_directory` 與工作目錄符合 Envelope；Repository 可讀取不代表 Connector 已掛載。
3. 若重用既有 Thread，該 Thread 必須 idle、沒有 active Heartbeat、沒有衝突中的任務，且 Scope／Plan 相容；否則建立新的 Plan-bound 子 Thread。
4. 歷史 Thread transcript、TOML、設定文字或先前成功紀錄只能支援 Fact，不得取代本輪 live Preflight。

Handler 不存在、Host／Project 不符、Thread 狀態不明或 Preflight 無法完成時，狀態必須為 `handler_unavailable_failed_closed` 或 `blocked`，並回傳 Handoff；不得要求以手動 TOML 或聊天訊息替代正式控制面。

若`verification_stage: development`且不依賴Connector，Envelope可引用既有Frozen Plan並只列`task_id`、write set、Contract refs、目標測試與停止條件；終態使用Development Receipt。Connector或營運狀態不明時仍須使用嚴格失敗關閉路徑。

子 Thread 的執行規則：

- 只能讀取與修改 Envelope 授權的範圍。
- 不得選擇或更換語言、Runtime、資料庫、Model、Framework、Module／Seam 或遷移策略。
- 不得呼叫 Risk、Broker、建立投資決策或改變 Paper／Live 權限。
- 不得修改 Plan、Decision、Scope、Policy、Registry 或歷史 Evidence 來讓自己通過。
- 不得與另一個子 Thread 同時修改同一 Module、外部契約、Registry 或共享模板。
- 若需要新增檔案、改變契約、擴張範圍或改用 Luna，立即停止並回傳 `needs_scope_change`。
- 若 Connector Preflight 失敗、Required Handler 未掛載、Surface／Host／Project／工作目錄或 Thread 重用條件不符，立即停止並回傳 `handler_unavailable_failed_closed` 或 `blocked`。

### 6. CHILD_REPORTING：子 Thread回報與交接

Development只回傳輕量Receipt，父Thread驗證後納入同一批次；不得將它當成Milestone或Release Evidence。以下段落適用嚴格交接。

子 Thread必須使用schema v2的`workspace/templates/platform-execution-handoff.md`產生 Handoff，並回報：完成的檔案、未完成項目、實際使用 Model、Connector Surface／Host／Project、Preflight 與 Thread 重用結果、測試結果、變更雜湊、範圍偏差與下一步。

子 Thread在Handoff封存後同時產生外部 Parent Report：`task_id`、`status`、`terminal_status`、`child_thread_id`、`fanout_batch_id`、`changed_paths`、`changed_files_sha256`、`tests`、`blockers`、`handoff_path`、`handoff_sha256`、`commit_sha`、`remote_sha`與`next_step`。`terminal_status`必須與Handoff唯一的頂層`status`相等；`complete`只允許全數passed tests與空blockers，其他終態必須有blocker或failed/not_run evidence。Native Subagent必須由原生終局 return／notification回傳；Standalone Thread必須使用訊息或父 Thread polling acknowledgement。聊天回報不能取代Handoff。

若Frozen Plan啟用可執行Gate，父Thread必須為每個child建立`ExpectedParentReportBinding`，External Parent Report必須是嚴格JSON並符合`workspace/templates/platform-parent-report.yaml`，只可由`internal/orchestration.DecodeAndValidateParentReport`連同完整expected binding驗證。未知欄位、trailing value、identity mismatch、raw noncanonical／ADS path、Repository escape、SHA雙射、commit／remote binding或transport未知時，必須fail closed。

`complete` 只代表子任務完成，不代表架構、Release、Automation、Paper 或 Live 已放行。

### 7. FANIN_VERIFYING：父 Thread收斂與驗證

Development Fast Path 每批只執行一次輕量 fan-in：驗證 Development Receipt、重新讀取 changed paths、確認 write set 與執行目標測試。若只發現已凍結契約內的局部整合差異，父 Thread可退回原子任務做一次有界修正；第二次仍失敗即停止並升級，不新增修正子任務。以下嚴格 fan-in 步驟只適用 Milestone／Operational Strict Path。

父 Thread 在 `EvaluateFanInVerification` 提交 `FanInVerification.ExpectedFanoutBatchID`；所有 child binding 與 Report 的 `fanout_batch_id` 必須與其相等。JSON Schema Draft 2020-12 `pattern`／conditional、test-only `Draft202012Validator` executable extension 與 `DecodeAndValidateParentReport` 必須共同驗證同一 payload matrix；extension 必須實際驗證 expected binding、canonical resolver、commit/remote equality 與 digest 雙射，拒絕 required arrays 的 `null`，且保存 task、child、Handoff 三種獨立 duplicate regression。

父 Thread是唯一 fan-in驗收者，必須：

1. 等待同一`fanout_batch_id`的全部子任務達到終態並收到每一份完整外部 Parent Report。
2. 重新讀取全部封存Handoff，建立每個`ExpectedChildEvidence`並重新計算Handoff與每份`changed_files_sha256`；確認task、child、batch、終態、Handoff path與SHA皆精確一致，且不把子 Thread的自評當作驗收。
3. 依本Workflow的canonical repository-relative component path契約正規化最終write set，檢查沒有component相等或祖先／子孫衝突，並確認沒有未序列化的共享 Contract／Registry／Template寫入。
4. 執行 Frozen Plan要求的 aggregate tests、Audit及適用的 Decision Impact Rescan。

父Thread只可在Decision Impact Rescan中寫入acknowledgement、fan-in result、所引用Handoff path與SHA-256；不得修改Handoff或Frozen Plan。

可執行Gate的fan-out preflight使用`internal/orchestration.EvaluateFanOutPreflight`與`OSResolver`（測試可注入filesystem Resolver），必須確定執行Plan-bound `max_parallel_children`。`EvaluateFanInVerification`只在fan-in驗證終態Handoff／Report數量與綁定。`CanonicalRepositoryPath`或`DetectWriteSetConflicts`無法判斷symlink、junction、最近既有祖先或Repository containment時，結果必須是`blocked`。重用 Thread 時，必須獨立驗證及保存 `previous_handoff_status` 與 `previous_parent_fan_in_status`；exact Parent Report replay 只可透過 test-only stdin JSON envelope（`report`、`expected_binding`、`repository_root`），不得使用環境變數承載治理狀態。

若任一依賴未滿足、write set重疊、共享資源未序列化、Handoff缺失、Parent Report缺失或未達終態，fan-in狀態為`blocked`；不得由任何子 Thread宣稱批次或總任務完成。

### 8. VERIFYING：主 Thread 與獨立驗證

Development依Receipt重新讀取實際檔案並執行目標測試。Milestone Verification依Handoff重新讀取實際檔案與雜湊，集中執行完整確定性測試、YAML／JSON驗證、Contract Baseline、`report audit`、Review與Decision Impact Rescan。

以下任一條件成立時，必須增加獨立 `review_agent` 或 Operational QA：

- 修改外部 CLI／Evidence Contract。
- 修改多個 Module 或共享 Seam。
- 變更進入 Automation、Paper、Live、Risk、Broker 或 Release。
- 修改 Model Routing、成本、權限、部署或復原策略。
- 修改 Connector Handler、Surface／Host Binding 或 Thread 重用／建立控制。

### 9. RELEASE_READY／COMPLETE：版本控制同步

只有驗證成功、第二次 Impact Scan 的 `unresolved_items: 0`、適用的 Release Gate 完成，且版本控制同步確認本機與遠端 SHA 一致後，主 Thread 才能回報完成。

若變更不會進入 Automation、Paper 或 Live，可以標記 `operational_preflight: not_applicable`，但必須說明理由；後續若被納入營運 Release，必須重新執行完整 Operational Preflight 與獨立 QA。

## 平行化規則

- 預設序列執行。父 Thread只能在`FANOUT_PREFLIGHT`確認所有依賴已由父層驗證、write set完全分離、且沒有共享 Contract／Registry／Template後，依 Plan-bound `max_parallel_children`啟動同批次子任務。
- write set必須先依下列Windows契約正規化，再以component判定衝突：拒絕空、絕對、磁碟代號、UNC／裝置與Repository外路徑；統一`/`與`\\`、解析`.`／`..`與尾端分隔符；解析所有既有symlink／junction及最近既有祖先；以實體Repository根目錄的`OrdinalIgnoreCase`比較並輸出`/`分隔的relative component序列。實體解析未知、失敗或逃逸Repository即`blocked`。僅component相等或完整祖先關係為衝突，故`a/b`與`a/beta`不衝突，`a/b`與`a/b/c`衝突。共享 Contract、Registry或Template一律序列化，不能以事後合併處理。
- 目前唯讀 discovery的治理預設批次上限是2；它不是全域 Codex capacity或設定。寫入型工作仍預設序列，除非 Frozen Plan明確通過上述檢查。
- Plan 先列出 blocking edges；後續子 Thread只能依賴已完成、已由父 Thread驗證並有 Handoff／Parent Report的前置任務。
- 主 Thread 在子 Thread 修改期間不得同時修改相同路徑。
- 任何合併衝突視為 `needs_scope_change` 或重新規劃，不由子 Thread 自行選擇保留哪一邊。

## 停止條件

- Plan、Scope、Decision 或 Handoff 雜湊不一致。
- `orchestration_mode`、`fanout_batch_id`、`write_set`、共享資源參照或 Parent Report transport缺失或不一致。
- 任一依賴未經父 Thread驗證、write set重疊、共享 Contract／Registry／Template未序列化，或任何終態子任務缺少 Parent Report／Handoff。
- 子 Thread 的實際 Model、Skill、Thread ID 或路徑不符合 Envelope。
- Connector Preflight 未通過，或實際 Surface、Host、Project、`working_directory`、Required Handler 與 Envelope 不一致。
- 重用中的 Thread 有 active Heartbeat、Scope 不相容或狀態無法驗證。
- 發現未授權 implementation choice，或Luna／Terra任務類型與活動Model路由不符。
- 測試、Contract Baseline、Audit、Impact Rescan 或必要 Release Gate 失敗。
- 需要 Risk、Broker、Paper／Live 或 Automation 權限但未完成對應治理。

停止後保留可恢復狀態，建立 `blocked` 或 `needs_scope_change` Handoff；不得以聊天文字宣稱已完成。
