---
decision_schema_version: 1
decision_id: rc18-formal-automation-control-plane-20260802
created_at: "2026-08-02T09:20:44.7965502+08:00"
owner: Governance Release Manager Agent
status: failed_closed_requires_new_release_authorization
impact_scan_status: in_progress
unresolved_items: 3
authority_effect: none
investment_decision: false
risk_approval: false
execution_authorization: false
paper_expansion_permitted: false
live_effect: none
---

# RC18 正式零交易 Automation 控制面建立與安全修正

## 決定

依使用者精確批准，以正式 `codex_app__automation_update` 建立
`ai-quant-lab-rc18-qa-runtime`，固定名稱「AI Quant Lab RC18 QA Runtime 零交易驗收」、
每日 23:55 Asia/Taipei、Project `544ac81c-9bd2-4740-8adc-e04695f16be5`、
`C:\repos\AI Quant Lab`、`gpt-5.6-sol`／`xhigh`、失敗執行才通知、本機執行、
`danger-full-access`／Windows elevated／approval never，且只允許 Ops、Report 與正式控制面
的零交易 Operational QA。

正式 create 雖接受 `PAUSED` 請求，第一份去敏觀測卻顯示實際為 `ACTIVE`。此狀態不符合批准
設定，因此未等待排程，立即使用正式 Handler 修正為 `PAUSED`。修正後已取得短效控制面
Confirmation，以及 Definition／Registry／Manifest 同步後的 current-definition 設定觀測；
目前 `configuration_verified=true`、`runtime_verified=false`、`new_risk_permitted=false`。

本決定完成正式設定層與 Freeze 前的同步邊界。RC18 在 release-scoped Audit、精確 Git 固定點與
Release Manager Freeze 完成前仍保持 `draft`；Freeze 後才可在同一正式 Automation 執行唯一一次、
最多 300 秒的零交易 Runtime QA。完成後必須立刻恢復 `PAUSED`；任一 required scenario 為
failed 或 unknown 即維持 failed closed。

## 直接證據

- 初始 ACTIVE 觀測：
  `workspace/automation/control-plane/2026-08-02/automation-control-plane-4159a1686a76eb6951cd.json`，
  SHA-256 `5ca0827dc6abff3335d3b1dd524f1ba6223404fe94d91adf452a1e0bab7eb765`。
- 修正後 PAUSED 觀測：
  `workspace/automation/control-plane/2026-08-02/automation-control-plane-e6f91860169a136ecf1c.json`，
  SHA-256 `16b123ac47c0bc49534f81c8660cc6262b3b4f583dbf74d0f32b540789fc0695`。
- 正式 PAUSED Confirmation：
  `workspace/automation/control-plane/2026-08-02/automation-control-plane-confirmation-9ad907b4b2fa1a729e05.json`，
  SHA-256 `8e0ec94d2b57d31902bfcd3718f7c81858b5f0639682018905605c86b4e112d3`；
  `scheduler_execution_verified=false`、`live_acceptable=false`。
- 最終 current-definition PAUSED 觀測：
  `workspace/automation/control-plane/2026-08-02/automation-control-plane-fea25be5c35afe576a33.json`，
  SHA-256 `cfe41f8a7b244edba286d9bde658fc8acff704ada6de890f1b9af0844ea0f9c5`；
  `configuration_verified=true`、`runtime_status=not_queried`、`runtime_verified=false`。
- Incident：
  `workspace/incidents/rc18-formal-automation-create-status-divergence-20260802.yaml`；根因與正式
  activation history 保持 `unknown`，不得從本機設定或未結構化 view 推定。
- Frozen QA Plan Artifact：
  `workspace/qa/test-plans/operational-qa-plan-bbdec82a447bc24f7e33.json`，
  SHA-256 `f29ee66e491f0aa98f3ca7b1e1986932e6e80838d75ac067fb6c94bfdcdcb0e5`；
  `new_risk_permitted=false`、`live_effect=none`。
- Pre-Freeze 正式 Task history 收集與獨立驗證：
  `workspace/qa/evidence/tmf-paper-rc-20260802-18/pre-freeze/formal-task-history-collector-receipt.json`，
  SHA-256 `597563326f796a5dceac81c60a18c69b308fd205e7aa42827690a07951eb9f27`；
  `workspace/qa/evidence/tmf-paper-rc-20260802-18/pre-freeze/formal-activation-history-validation.json`，
  SHA-256 `523c10a302ac6d2acf96427cb6650563c2fd68b2c5e4dcceed61c715d30944fb`。
  驗證結論為 `no_pre_plan_task_or_run`；Provider activation history endpoint 與根因仍為 `unknown`。
- Plan 後獨立離線驗證：完整回歸 178/178；Ops Preflight 32/32、`offline_verified`，Receipt
  `workspace/release-preflight/executions/ops/ops-preflight-execution-5b7befec49154c119f14b4eacfddc395.json`，
  SHA-256 `f4913a82657fbbae57adac11363983d780e3e55c1951fddf9cdcfa5a3a9b1c0c`；
  Report Offline Preflight `offline_release_ready`、`runtime_verified=false`，Receipt
  `workspace/release-preflight/executions/report/report-preflight-execution-ce81f3cf89d649b44c6795db0e860.json`，
  SHA-256 `5b8a94fb61aa47243656cde28730bf8b8923a9a49100912aa4690d4724fcd38d`。

## 後續 release-scoped Audit 發現

正式 Audit run `1089ab71fef6426fa8d123057e780fb8` 已證實上述 32/32 只重放既有 Manifest，
其 32 組合格原生 Trace 綁定的是正式控制面建立前的 Candidate Definition；它們與目前
Definition SHA-256 `a4e4060d922bc1b75da2ebad50d5dad2e44b14c4f3d87cbf0eae438fed83b99d`、
Candidate Definition Bundle SHA-256
`c7bcf6119550506bfaddb9c011e4bb795556ec118117a95b422803398f5fd03e` 不一致。Audit 因此回傳
`release_scoped_audit_native_trace_invalid`，不得把離線 32/32 冒充目前正式候選已通過 Audit。

RC18 也不能以 Draft 修訂就地重綁新的版本化 Evidence：`ops release amend-draft-bindings` 契約
只允許同一路徑既有 Binding 的 SHA-256 修訂，明確禁止新增、移除與改路徑；正確重建必然產生
新的 Scenario、Trace、Builder／Report Manifest 與 Result 路徑。覆寫舊 Evidence 或放寬此守門
都會破壞不可變證據，因此不採用。

RC18 現在維持 `draft`、正式 Automation 維持 `PAUSED`，禁止 Freeze 與 Runtime QA。
事件證據記錄於
`workspace/incidents/rc18-post-control-plane-candidate-binding-invalid-20260802.yaml`。正確修復需要新的
Release 與正式 Automation 身分批准；在取得該授權前，本決定狀態為 failed closed。

## 不變邊界

- 日盤、夜盤與跨午夜仍全部是 required Session；本決定不縮減 Operating Scope。
- 禁止呼叫 Market 投資分析、Portfolio、Risk、Broker、Simulation 或 Live。
- 不建立投資判斷、委託、部位、新風險、Paper 擴張、Canary 或 Watchdog 權限。
- 受保護、quarantine、unsafe、raw-token 與 non-qualifying Evidence 只可依安全索引治理，
  不得讀取、複製、改寫、刪除或輸出原文。
- 既有 RC18 離線 Decision、initial scan、Builder／Report Offline Preflight 保持 byte-for-byte
  不變；本決定是後續控制面 Gate，不覆寫其歷史語意。
- Prompt 在正式 Handler 落盤時只移除最後一個 LF；去除該終止 LF 後的 UTF-8 SHA-256 與
  控制面 Prompt 完整一致。這是設定正規化證據，不是 Runtime 身分證據。
- Project、cwd、Handler、host、sandbox 與正式 Task 身分仍必須由後續原生 Runtime Identity
  Receipt 驗證；設定觀測與 view 卡片不得冒充。

## 影響掃描

初掃：
`workspace/decision-impact-scans/rc18-formal-automation-control-plane-20260802-initial.yaml`，
SHA-256 `0deda3c9d85a951a7e35973e461cf613d0a431f7a02a58a46a9e8fab9f2b50e0`，
記錄 `unresolved_items: 8`。

當時的同步完成掃描：
`workspace/decision-impact-scans/rc18-formal-automation-control-plane-20260802-final.yaml`，
曾記錄 `unresolved_items: 0`；但該掃描早於上述 Audit 發現，現已被
`workspace/decision-impact-scans/rc18-formal-automation-control-plane-20260802-failed-closed-rescan.yaml`
取代，不再代表目前狀態。fresh Secret Scan 已通過；release-scoped Audit 未通過，Git 固定點、
Freeze 與 Runtime 均不得進行。
