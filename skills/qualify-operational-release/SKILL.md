---
name: qualify-operational-release
description: 獨立驗證AI Quant Lab營運Release、正式Automation執行環境、Runtime寫入、Retry、Watchdog、告警備援、實際Exposure Scope E2E與回歸測試。當任務涉及新增或修復Automation、Tool、Runtime、通知、Paper／Live流程，或需要判斷能否進入Canary、恢復排程及宣稱operational_ready時使用。
---

# 獨立驗收營運 Release

## 原則

- 先依 `rules/experimental-paper-fast-path.md` 區分日常 Paper、有界修復與實質交易／風險能力變更。有界安全修復的獨立檢視只判斷本次受影響鏈、五條安全線、目標回歸與正式 AWS 零交易演練；不使用下面的全平台 Frozen Plan／Canary 流程。必要證據缺失仍阻止受影響恢復；通知、無關 Session 或舊平台收據不另設門檻。

- 先讀取`agents/operational-qa/AGENT.md`、`rules/architecture-and-operational-release-gates.md`、
  `rules/operational-release-freeze.md`、`rules/runtime-cycle-integrity.md`及活動Automation Contract。
- 以`workspace/templates/operational-qa-test-plan.yaml`建立版本化測試計畫；執行前先固定範圍、預期結果與必要Evidence。
- 先執行`report operational-qa-plan --plan <plan.yaml>`取得Frozen Plan Artifact，再交由
  `ops release freeze --qa-plan <artifact>`綁定；不得直接以原始YAML代替。
- QA Agent不得驗收自己撰寫、修改或放行的Release內容；獨立性無法證明時輸出`unknown`並停止。
- 只透過`ops`、`report`與正式Automation控制面取得證據；禁止直接SQL、第三方API、Risk、Broker與Live。
- 分開判斷`offline_verified`、`configuration_verified`、`runtime_smoke_verified`、
  `runtime_cycle_verified`及`investment_validated`，不得以較低層證據冒充較高層。

## 測試計畫

1. 固定Release、Scope、Context、Contract、Definition及Policy SHA-256。
2. 明列Release實際Signal、Execution、Holding與Exit所涉及的Session；平台能力測試另依該Release宣稱的能力範圍驗證。
3. 為每個情境先定義：
   - 測試層級與正式執行身分；
   - 前置條件、刺激、預期結果及停止條件；
   - 零投資、零Broker、零Live權限聲明；
   - Evidence路徑、SHA-256與可接受狀態。
4. 至少涵蓋：
   - CLI與資料庫完整性；
   - 離線Replay；
   - 正式Automation同身分Runtime寫入冒煙；
   - DB唯讀、Cycle未建立、Claim後崩潰、Terminal遺失及Outbox失敗；
   - 主排程／Retry冪等性與Watchdog；
   - 獨立於主要Runtime失敗點的告警路徑；
   - Release實際Exposure Scope的加速E2E；
   - 真實完整市場週期Canary。

## 執行順序

1. 執行`ops health`、`ops db verify`及`ops release verify`。
2. 執行Repository測試、逐情境Replay及`report operational-preflight --target offline_release`。
3. 從正式Automation控制面啟動零交易權限Smoke：
   - 使用與日常排程相同的專案、工作目錄、Sandbox與執行身分；
   - 實際建立測試Cycle、Claim、Heartbeat及Terminal；
   - 證明Runtime與Artifact Outbox可寫；
   - 不呼叫Market、Portfolio、Risk或Broker。
4. 執行故障注入並證明：
   - Fail Closed成立；
   - Cycle不存在時Watchdog仍能告警；
   - Runtime或Outbox不可寫時仍有獨立通知；
   - Retry只有一次且不建立競爭交易流程。
5. 執行Release實際Exposure Scope的加速E2E；跨Session能力不得用單一Session代替，純日盤歸零Release不要求無關夜盤。測試時鐘Evidence不得冒充真實市場週期。
6. 前五步全部通過後，才允許未來真實Canary開始累積。
7. 以`report operational-qa --result <result.yaml>`產生`canary_entry` Decision；只有`passed`
   才可交給`ops release activate-canary --qa-decision <artifact>`。
8. 對修復執行完整回歸，不得只重測原失敗情境。
9. 真實Canary達門檻後，以`automation-canary`作為`real_market_canary` Evidence，另產生
   `operational_ready` Decision，再由`ops release promote-operational-ready`升級；不得自動升級。
10. 執行直接相關Audit、秘密掃描與Release Binding檢查，不建立全域固定點重掃。

## 放行判定

- `passed`：全部必需情境、正式Runtime Smoke、故障告警、E2E、Audit與獨立性均通過。
- `failed`：任何必需情境有可驗證失敗；停止Release推進與後續新風險。
- `unknown`：時間、執行身分、Sandbox、Evidence、告警送達或獨立性不可驗證；效果等同拒絕放行。

QA通過只允許進入下一個Release階段，不授予策略、Risk、Broker、Paper擴張或Live權限。
QA不得以文字建議覆寫`ops`、`report`、Risk Tool或Broker Tool結果。

## 產物

- 測試計畫：`workspace/qa/test-plans/<qa_plan_id>.yaml`
- QA執行證據：由`ops`、`report`及正式Automation控制面產生
- QA判定：`workspace/qa/decisions/<release_id>-<timestamp>.yaml`
- 缺口：`workspace/tool-gaps/`或`workspace/incidents/`
- 交接：`workspace/handoffs/`

現有Frozen Release不得回填新QA證據；若QA規則、測試計畫、Automation Definition或Release Binding改變，
建立新Release並重新驗收。
