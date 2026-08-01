# RC10 候選修復契約與放行邊界

- `decision_id`: `rc10-candidate-remediation-contract-20260731`
- `impact_scans`:
  - `workspace/decision-impact-scans/rc10-candidate-remediation-contract-20260731-initial.yaml`
  - `workspace/decision-impact-scans/rc10-candidate-remediation-contract-20260731-post-tool-sync.yaml`
  - `workspace/decision-impact-scans/rc10-candidate-remediation-contract-20260731-post-release-draft.yaml`
  - `workspace/decision-impact-scans/rc10-candidate-remediation-contract-20260731-post-artifact-classification-policy.yaml`
  - `workspace/decision-impact-scans/rc10-candidate-remediation-contract-20260731-preflight-scenario-derivation-blocked.yaml`
  - `workspace/decision-impact-scans/rc10-release-scoped-audit-hardening-20260731-initial.yaml`
  - `workspace/decision-impact-scans/rc10-release-scoped-audit-hardening-20260731-post-sync.yaml`
- `decided_at`: `2026-07-31T17:19:20.0308727+08:00`
- `decided_by`: `Governance / Release Manager`
- `status`: `approved_pending_propagation`
- `impact_scan_status`: `blocked`

## 決策

建立下一個全新 Release 的 RC10 候選修復契約，處理既有 GitHub QA Issues #1 至 #6；RC8、RC9
維持 Frozen 且不得原地修改。候選內容包括：UTF-8／Capability Material 邊界、正式 Runtime
Identity Receipt、原生 Fault Injection、版本化 Regression Inventory 與 Operational Cycle E2E、
release-scoped quarantine-aware Audit、零交易權限的 Heartbeat 驗證，以及並發 Claim 的唯一 Winner。

## 邊界

- 依已確認 Operating Scope，日盤、夜盤、跨午夜皆為 required Session。
- 不改變市場、商品、資金、Risk 限額、Broker 出口、Paper／Live 權限或任何 Automation 狀態。
- 不啟用 Canary、Watchdog、Paper 新風險排程或 Live；沒有獨立 Operational QA Decision 前一律
  `failed_closed`。
- 正式 Automation Runtime、Heartbeat Receipt、Operational Preflight、release-scoped Audit 與獨立
  QA 必須由 Release Workflow 在新 Release 中重新產生；本候選離線測試不能替代它們。
- quarantine、unsafe、raw token 與 non-qualifying Trace 僅可由安全索引引用，絕不讀取、複製、
  改寫、刪除或提交原文。

## 未完成條件

本 Decision 在新 Release 建立、完整驗證、影響掃描固定點、範圍明確 commit／push，以及獨立
Operational QA／Release Manager 驗收前不會完整生效。未分類 Runtime Artifact 阻擋安全 commit
的 GitHub Issue #7 仍為明確阻擋。

## Release-scoped Audit Schema 2

RC10 的 Audit 候選契約已收緊為完整 Change Set 覆蓋：Scope Manifest 必須綁定同一 Release、cycle、
Change Set 與 Artifact Inventory，且 `safe_artifacts` 只能排除 Scope Manifest 本身。任何
`workspace/release-preflight/traces/**`、Runtime、Automation Control Plane、Audit 產物、`.env`、
絕對路徑、跳脫片段或 symlink 均在雜湊前拒絕。

quarantine 只接受固定 selector 與安全 Inventory；Inventory 必須明示未列出原始路徑、未讀原文、
僅安全索引及精確項目計數。此修復不讀取隔離原文、不增加 Canary／新風險／Paper／Live 權限，
也不能替代完整全域 Audit、正式 Operational Preflight 或獨立 Operational QA。

Owner 候選驗證已取得 Report `74/74` 與完整版本化 Regression Inventory `107/107`；原生 Audit
Artifact Sink 故障注入以 exit code `6`、`fault_observed: true`、`failed_closed: true`、
`audit_artifact_written: false` 終止。這些仍是離線候選驗證，不是獨立 QA Decision 或 Release 放行。

先前建立的 `tmf-paper-rc-20260731-10` Draft 因四個 Report／Registry Binding 漂移而
`release verify` 失敗，已依 Release Manager Workflow 退役；未 Freeze、未啟用 Canary、未增加新風險。
正式 Release ID 必須由下一次 `ops release create` 使用全新 Manifest 產生，不能沿用或竄改已退役 Draft。

## 2026-07-31T21:23:54.9392856+08:00 全新 Release 候選

- 已由 `ops contract derive` 從不可變 `2.2.0` 派生 `2.3.0`，綁定
  `tmf-paper-rc-20260731-11`；來源檔雜湊維持不變。
- 新 Release 採單調遞增 `-11`，不重用已退役 `-10`；這是既有 RC10 修復工作流的下一個正式
  Release ID，並非修改 Frozen RC8 或 RC9。
- 已建立 `rc11-operational-qa-runtime-definition-1.0.0.yaml` 作為 `PAUSED`、零交易的版本化 Definition
  候選。它不是正式控制面建立收據，不能證明 Scheduler、Runtime 或 Operational QA 已執行。
- 目前可呼叫的 Codex App 能力只提供 Project／Thread 操作，沒有 Automation Handler；Windows
  應用程式控制技能又明文禁止自動操作 Codex Desktop。因此沒有使用直接 TOML 備援，狀態維持
  `formal_control_plane_unavailable_failed_closed`。
- `analysis_as_of` 為 `2026-07-31T21:21:52.0764305+08:00`（Asia/Taipei）。歷史事件為 Contract
  派生與本機版本化 Definition 建立；目前沒有已驗證執行中的 Automation，未來排程與 Runtime
  均為 `unknown`。交易影響為零，Canary、Watchdog、Paper 新風險及 Live 均關閉。

## 2026-07-31T21:34:02.4635654+08:00 RC11 Draft 與 Scoped Audit

- `ops release create` 建立 `tmf-paper-rc-20260731-11` Draft（run
  `fd085d47080a4544a8797d8608c7d1ee`），19 個 Binding；沒有 Freeze 或 Canary 效果。
- `ops release diff`（run `b7005bdbd3da44a7aa7c4e41e27bfe5f`）與 `ops release verify`
  （run `1570286aba874af2a5e0a019c105e2f3`）均為零漂移。Release 仍是 `draft`，QA Plan 為 null，
  QA Decisions 為空。
- 首次 scoped Audit 因 YAML `cycle` 型別不是字串而安全拒絕；只更正 Scope 自身後，第二次執行
  （run `4735e4966e7e4ed2a2eda112752e0932`）取得 Terminal passed：宣告候選 44、實際稽核 43，
  唯一排除為 Scope 本身；`raw_quarantine_read: false`、`canary_eligible: false`、`new_risk: false`、
  `live_effect: none`。
- Audit Artifact 為
  `reports/audit/release-scoped/tmf-paper-rc-20260731-11/2026-07-31/audit-0ce842c1aeeb.json`，
  SHA-256 `c6c7768152b10a6e733d71820d3a576fa08ca0659c8194c45c8b2e4ea101a49e`。
- 這只解除 Issue #5／#7 的 Owner scoped Audit 子項；正式 Automation 身分與獨立 Operational QA
  仍未通過，不能 Freeze、啟用或提交推送。

## 影響掃描

- 初始掃描：`workspace/decision-impact-scans/rc10-candidate-remediation-contract-20260731-initial.yaml`
- 新 Release 候選初始掃描：
  `workspace/decision-impact-scans/rc11-release-candidate-and-paused-automation-definition-20260731-initial.yaml`
