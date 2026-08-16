---
gap_id: multi-automation-operational-qa-plan
created_at: 2026-08-15T20:03:00+08:00
reported_by: independent-operational-qa
workflow: tmf-foreign-positioning-agent-paper-canary-20260815-rc1
step: freeze_pre_execution_operational_qa_plan
status: open
---

# 缺少的 Tool 能力

## 需要的 CLI 契約

`report operational-qa-plan` 與 `ops release verify|freeze` 必須能對同一個 Release 精確綁定並驗證多個正式 Codex Automation Definition、Prompt、Registry entry、Candidate Bundle entry 與各自的同身分 Runtime Smoke。

目前 schema 1 只接受單一 `automation_definition`，正式 Runtime Smoke 也只允許一個固定 `formal-control-plane-same-identity-runtime-smoke` 情境；但本 Release 的控制面同時包含 `ai-quant-lab-paper-premarket` 與 `ai-quant-lab-paper-intraday`。

## 為何阻塞

若只選其中一個 Definition，另一個會產生 Paper 決策的正式 Automation 沒有被 Frozen Plan 或正式 Runtime Smoke 涵蓋，無法證明完整 Release 身分、工作目錄、Sandbox、Retry 與零交易權限。

RC1 目前另有可重現的前置失敗：

```text
python tools/ops/bin/ops.py release verify --release-id tmf-foreign-positioning-agent-paper-canary-20260815-rc1
release_semantic_cross_binding_invalid (required_release_bindings)
Release缺少Definition、Prompt、Contract、Registry、Candidate Bundle或必要Ops／Report Tool Binding
```

Manifest 也未包含現行 QA Plan schema 強制要求且必須屬於同一 Release 的 `model_policy` 與 `cost_policy` Binding，因此 `report operational-qa-plan` 不能合法產生 Frozen Plan Artifact。

## 不可採用的繞過方式

- 不得只驗收盤前 Automation，卻宣稱盤中 Automation 已驗證。
- 不得把互動式 Shell、Repository 單元測試或 PAUSED Definition 當成正式 Runtime Smoke。
- 不得手工製造 Frozen Plan JSON、Runtime Receipt 或 Automation 控制面 Evidence。
- 不得在正式 Automation handler 不可用時以 TOML、Definition 或文字聲明冒充已建立的排程。

## 建議建立順序

1. 先讓 Release schema 能表示兩個 Codex Automation 的完整必要 Binding，或把它們拆成具有明確相依關係、各自可獨立 QA 的 Release。
2. 補齊同 Release 的 Model Policy、Cost Policy、Ops Tool 與 Report Tool Binding。
3. 讓 Frozen QA Plan 可以對每個正式 Automation 各有唯一同身分 Runtime Smoke 與啟用前後 PAUSED 證據。
4. 重新建立 draft RC，通過 `ops release verify` 後，才由獨立 QA 凍結事前 Plan 並開始測試。

## RC3 暫時處理

RC3 以單一零交易 QA Runtime Definition 加上不可分割的 Candidate Bundle、Registry composite gate 與 Release Manifest 雜湊，已可合法凍結事前 QA Plan。Frozen Plan 另把盤前、盤中與 AWS Runtime 各自列為 required scenario，並明定 QA Runtime Smoke 單獨通過不得放行。

本缺口仍維持 open：現行 `ops release verify` 的 schema 1 Semantic Gate 只會硬驗 Candidate Bundle 中的 QA Runtime entry，不會逐筆硬驗兩個 business candidate entry 或 composite gate。Canary 前仍必須由獨立 QA 逐一取得兩個正式 Automation 與 AWS Runtime 的原生證據；任一缺少或不明都必須維持 `unknown / paused_failed_closed`。

## RC3 Frozen Plan 後的原生 Replay 發現

獨立 QA 在 Frozen Plan 之後，以 `ops replay cycle` 直接載入 RC3 的完整 Candidate Bundle；Replay 在執行任何 scenario step 前即穩定拒絕，錯誤為：

```text
candidate_definition_alias_invalid: 候選Definition Alias不得為空
```

這不是只補一個 alias 就能完成的修正。依現行 `load_candidate_definition_bundle()` 的完整驗證順序：

1. 三個 entry 都必須提供非空的 `binding_aliases`；RC3 三個 entry 均缺少此欄位。
2. loader 只接受 `control_plane_transform` 或 `versioned_definition`；RC3 的盤前與盤中 entry 使用未受支援的 `versioned_business_definition`，因此補完 alias 後仍會得到 `candidate_definition_source_invalid`。
3. 若只把兩個 business entry 改標成 `versioned_definition`，其目前引用的 `agent-paper-premarket.yaml` 與 `agent-paper-intraday.yaml` 是 business schedule schema 2，不是 `versioned_candidate_identity()` 要求的 `automation_definition_record_schema_version: 1` 零交易 QA Definition，仍會得到 `candidate_definition_invalid`。

因此下一個 RC 必須讓兩個 business automation 使用 CLI loader 真正支援、且能重算完整 identity／prompt／definition digest 的候選表示方式，並新增一項會呼叫完整 `load_candidate_definition_bundle()` 的 semantic gate 或 regression test。只讓 `ops release verify` 的淺層 cross-binding 通過不足以證明 composite bundle 可執行。

同一輪獨立 QA 也以 RC3 Registry snapshot 分別呼叫 `report automation-config-inspect` 檢查盤前與盤中候選；兩者均回覆 `automation_config_not_found`。目前這個 read-only inspector 即使收到 versioned Registry snapshot，仍要求正式 Automation TOML 已存在，因此無法在正式 handler 不可用、Automation 尚未建立的階段產生候選設定 observation。這項限制不得以 Registry 文字內容冒充正式控制面證據。

RC3 的 Release Manifest 與 SQLite integrity 雖然通過，但完整 Candidate Bundle 無法被原生 Replay 載入；`rc3-release-composite-binding` 應判定為 `failed`，而不是 `unknown`。RC3 必須維持 frozen、paused、fail closed，不得授予 Canary。

## RC4 Offline Preflight 契約不相容

RC4 已以 schema 2 Candidate Graph 修正 RC3 的完整 loader 缺陷；Frozen Plan 後的原生 Replay 可載入三筆候選並通過完整 semantic graph。然而 `report operational-preflight --target offline_release` 的現行 reader 與本 Release 的活動 Operating Scope 不相容：

- reader 要求 `confirmation_status: confirmed`，活動 Scope 使用 `human_confirmed`；
- reader 要求舊式 `sessions.day/night: required`，活動 Scope 使用 `required_sessions: [day]` 並明確排除夜盤 Exposure；
- reader 固定要求 18 個平台情境，其中包含 `night_trade_round_trip`，但本 Release 的實際 Exposure 是日盤歸零，夜盤只允許零交易 fail-closed 相容性檢查。

因此不能藉由手工建立 Preflight Manifest 或加入無權限的夜盤交易 fixture 讓此 Gate 表面通過。`report operational-preflight` 在 RC4 應維持 `unknown / blocked_by_tool_contract`；這不否定已通過的 Candidate Graph 與 native offline Replay，但在 Tool 契約修正且以同一 Frozen Plan 重新產生原生 Preflight Evidence 前，不得把 Offline Preflight 宣稱為 passed，也不得進 Canary。

## RC4 候選圖修正

RC4 新增共用 `tools/common/candidate_graph.py`，並由 `ops release verify`、Replay prompt binding 與 Report native trace boundary 共用完整 Candidate Graph 驗證。Candidate Bundle schema 2 明確區分 `zero_transaction_qa` 與 `bounded_paper_decision`，整包重算 Contract、Definition、Prompt、Alias、Authority、Identity 與 digest；任一 entry 失敗時不得回傳部分結果。Release Semantic Gate 另要求 Composite 恰好包含一個 QA、盤前與盤中兩個 Paper candidate，且新 validator 與 tests 本身皆為必要 Release binding。

RC4 已修正 RC3 的 alias、unsupported source 與 shallow semantic loader 缺口；候選內容可在 `control_plane_state: not_created` 下合法驗證，而不冒充正式設定或 Runtime 已存在。正式 Automation handler 仍不可用，因此「候選設定可驗證」已解決，但「正式控制面建立與 Runtime 證據」仍維持 open／unknown，不能據此授予 Canary、Paper 新風險或 Live。

## RC6 Exposure-scoped Preflight 修正

使用者選擇只依策略實際 Exposure 驗收。Report 1.32.0 將 Preflight 情境拆成共通安全、日盤、夜盤與跨午夜四組；Architecture Scope schema 2 以 `required_sessions` 及 Signal／Execution／Holding／Exit 明確描述實際 Exposure。日盤限定策略只要求共通安全與日盤情境，額外加入夜盤交易 fixture 會被視為不屬於本策略的多餘證據而拒絕；平台夜盤與跨午夜相容性仍由 Operational QA 負責，不因本修正移除。

RC6 草稿已在隔離 SQLite 及正式本機 Ops DB 分別通過 `release create` 與 `release verify`：54 個 Binding、完整 Candidate Graph、Composite identity／authority 與 SHA-256 全部一致，`drift=[]`。Report 108 tests、Common 12 tests、Ops 84 tests 通過。這解決 RC4 的 Preflight reader／Scope 契約不相容，但仍未產生 Frozen QA Plan、正式控制面 Runtime Evidence 或 Canary 授權；後續必須由獨立 QA 對 RC6 重新凍結與驗收。

RC6 Frozen Plan 後，獨立 QA 在乾淨 commit `bcafa333...` 發現 `tests/cloud/test_agent_paper_handoff.py` 仍斷言已被取代的 Contract 1.0.0；直接相關 Cloud/Paper 回歸 41 tests 有 1 failure，因此 RC6 結論固定為 FAILED，不得因後續工作樹修正而回溯改寫。RC7 將 Contract／QA Definition 升為 1.1.1、修正該 assertion，並把 `cloud_agent_paper_handoff_tests` 新增為第 55 個 Release Binding。RC7 在隔離與正式本機 Ops DB 的 draft verify 均通過，另有 Common 12、Ops 84、Report 108、Cloud 36 tests 全數通過；仍需全新的 Frozen Plan 與獨立 QA。

## RC7 正式控制面建立後的設定檢查缺口

2026-08-16 由正式 `codex_app.automation_update` Handler 建立盤前、盤中與獨立 QA 三個 Automation，並以同一 Handler 全部設為 `PAUSED`。`ops release verify` 同時確認 RC7 在正式 Ops DB 為 `frozen`、55 個 Binding 相符且 `drift=[]`；本輪沒有觸發 Automation，也沒有呼叫 Market、Portfolio、Risk、Broker、simulation 或 Live。

建立後以 RC7 versioned Registry snapshot 執行三次 `report automation-config-inspect`，三次均原生產生去敏 Observation，但固定回傳 `configuration_verified=false`：

- 正式 Handler 把實際 Prompt 內容寫入 TOML；現行 Inspector 與 RC7 Registry 則要求 TOML 的 `prompt` 是 Repository 相對路徑，並再由該路徑重算 `prompt_sha256`。
- RC7 Registry 是建立前 Candidate snapshot，三筆 entry 都沒有 Inspector 必要的 `automation_definition_sha256` 或 `automation_config_sha256`；盤前與盤中也沒有 `versioned_definition`／`versioned_definition_sha256` 別名。
- Registry entry 的建立前狀態欄位無法讓 Inspector 取得精確 `PAUSED` 期望值；獨立 QA entry 只有 `desired_control_plane_status`，沒有 Inspector 目前只讀取的 `status`。

因此「正式控制面已建立且目前 PAUSED」可由正式 Handler 結果與只讀落盤欄位確認，但現行 CLI 仍不能合法產生 `configuration_verified=true` 的 Release Observation。不得直接修改 TOML、不得把失敗 Observation 改寫成通過，也不得原地修改 Frozen RC7 Registry／Definition／Manifest 來消除 Drift。後續修正必須先定義官方 Handler 的 inline Prompt 與 Registry path binding 如何同時驗證，並以新的 draft Release、完整 Binding 與全新 Frozen QA Plan 重跑；修正前 RC7 維持 `frozen / PAUSED / failed_closed`，不得進 Canary。

## RC11 正式設定檢查修正

RC11 已修正上述 inline Prompt 缺口。共用 Inspector 現在只在 Registry 明確指定 `prompt_binding_mode: inline_content` 時，先以原始 bytes 重算 Repository Prompt SHA-256，再把正式 Handler 儲存的 inline Prompt 與核准來源逐行比對；只容許換行格式與檔尾換行差異。既有 `path` 模式維持原行為，未知模式與任何內文漂移仍 fail closed。

同一輪另修正 Candidate Graph 對安全暫停狀態的過窄判斷：business candidate 只接受 `PAUSED_PENDING_OPERATIONAL_RELEASE` 或 `PAUSED_PENDING_CANARY_ENTRY_QA`，`ACTIVE` 與其他狀態仍拒絕。RC8、RC9、RC10 在正式 Ops DB 的既有失敗紀錄均未回寫或改判；RC11 先以隔離 SQLite 完整驗證，再於正式 Ops DB 建立全新 draft。

RC11 三個 `report automation-config-inspect` 皆原生回傳 `configuration_verified=true`、`configured_status=PAUSED`、`runtime_verified=false`，去敏 Observation SHA-256 分別為：盤前 `3716277aa4c682b9ed522c3eedc25ad949fd949931a19419a24076d62e3b230e`、盤中 `f54f5186d99aee445d9fbce2ae2731fc09f91fa68c4a6f91246909ac82871fed`、獨立 QA `2fa0f4c4539d857f621767685b104345abf901944884a1a70b8fd80b0aba32c1`。正式 `ops release verify` 對 RC11 的 57 個 Binding、完整 Candidate Graph、Composite identity／authority 與 SHA-256 全部通過，`drift=[]`。

這只解決「正式排程設定可以被合法驗證」；不代表 Runtime Smoke、Operational QA、Canary 或 Experimental Paper 已通過。三個 Automation 仍維持 `PAUSED`，RC11 下一步仍必須在新 Frozen QA Plan 下由未參與建置的獨立 QA 驗收。

## RC11 獨立 QA 失敗與 RC12 E2E 引用修正

RC11 的全新 Frozen Plan 後，獨立 QA 固定判定 FAILED：QA Prompt 第一段仍殘留「未參與 RC9 建置」，不能精確證明對 RC11 的獨立性；另外 `workflows/governance/automation-validation.md` 與 `tools/REGISTRY.yaml` 仍強制引用不存在的 `tools.report.tests.test_operational_cycle_e2e`。該測試於 cleanup commit `f0a8e3a` 與退役的 `tmf-experimental-paper-1.7.0`、舊日夜盤排程及逐次 Evidence 一併刪除，直接復原會重新建立兩套現行真相並違反零殘留規則。RC11 其餘 57 Bindings、PAUSED 設定、native replay、241 個 Python tests、47 個 Go tests 與兩個 fault probes通過，不得用來覆蓋這兩個 FAILED source blockers；RC11 保持 frozen／PAUSED／fail closed，沒有 QA passed Decision。

RC12 將 Prompt 的建置獨立性與驗收 Release 統一為 RC12，並把活動 E2E 契約改綁目前可匯入的 `AutomationValidationReportTests`、`OperationalPreflightReportTests`、`CandidateGraphTests` 與四個 Go Paper Runtime packages。新 Cloud handoff regression 會逐一匯入 Registry 宣告的 test targets，並要求 Workflow 明列相同 targets；任何被刪除、改名或不存在的模組會直接失敗。這只修正來源引用，完整 native preflight scenario／trace manifest、正式 Runtime smoke、AWS current-state 與 Canary 仍須由 RC12 的全新 Frozen QA Plan 驗證。

RC12 三個正式設定觀測均為 `configuration_verified=true`、`configured_status=PAUSED`、`runtime_verified=false`：盤前 Observation SHA-256 `ed3f98fe09a09817602ccfb8107c7bb772d05bf932f7f072b29710c1f8be4f36`、盤中 `7bae3abacb404afeef98a5384f61514514ece05b8bf09a05a5056859c7d6d8d1`、獨立 QA `d02828ff3d86a482753209fa017ebefeb317a71dc8a5411377aa05837ddc70b1`。RC12 先在隔離 SQLite、再在正式 Ops DB 通過 58 個 Bindings 與完整 semantic graph，`drift=[]`；新增的第 58 個 Binding 固定活動 `automation-validation.md`，避免 Workflow 與 Release 測試宣告再次分離。逐次 Observation 與隔離 DB 完成用途後不提交 Repository。

## RC12 Frozen QA Plan 測試清單錯誤

RC12 的獨立 QA 已完成 19/19 native offline preflight、171 個 Python regression、Registry 所要求的四個 Go package 及兩個 fault probes，所有實際執行項目均通過；但 Frozen QA Plan 的 `regression_targets.go` 明細漏列 Registry 明確要求的 `./internal/opsruntime`，並誤列額外的 `./cmd/quant-cloud-runtime`。Plan 已凍結，不得以事後補跑成功回寫為通過，因此 RC12 固定判定 FAILED，沒有 QA passed Decision 或 Canary authorization。

RC13 必須從活動 `tools/REGISTRY.yaml` 的 `exact_active_contract_e2e.go_packages` 取得完整四項清單，在 Plan 凍結前逐項固定並比對：`./internal/agentpaper`、`./internal/agentpaperexecution`、`./internal/opsruntime`、`./internal/paperrisk`。額外 Cloud Runtime tests 可獨立執行，但不得取代或混入 Registry-required 四項清單。三個正式 Automation 在 RC13 建置與重新驗收期間仍必須維持 `PAUSED`。

RC13 已把上述集合相等規則同時加入 QA Prompt、`automation-validation.md` 與 Cloud handoff regression；活動測試會要求 Registry 四項順序與內容精確相同，並要求 Workflow 明列每一項。正式 QA Prompt 已由 `automation_update` 再同步且保持 `PAUSED`。RC13 三個 `automation-config-inspect` 均為 `configuration_verified=true`、`configured_status=PAUSED`、`runtime_verified=false`：盤前 Observation SHA-256 `cec91caf7b81235e5d1f896b71047437831ad8cf5b1ccf18a2e992d168389e32`、盤中 `9af2e449a93027d312a3169752046bc58e7e5d5d5f0696319d802bbb4fba07e4`、獨立 QA `24e2725fe6bd08fa920c980fd7dc53f8428b76e8dc485e962c57ce01d2ba0f32`。這仍只證明設定層，不能取代全新 Frozen Plan、Runtime smoke、AWS current-state 或三日 Canary。
