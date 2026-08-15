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
