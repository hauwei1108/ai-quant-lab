---
report_id: untracked-artifact-inventory-20260808
created_at: 2026-08-08T00:29:27+08:00
report_type: untracked_artifact_lifecycle_triage
status: preliminary_aggregate_classification_no_mutation
repository: AI Quant Lab
head: b6cdb2edbd99daca3a65ae1e2dcadbb493553dd8
snapshot_command: git -c core.quotepath=false status --porcelain=v1 -z --untracked-files=all
snapshot_sha256: 79f339fe8195edbd9a63082fcdadb8ef545872aee470a0dcc0ab0656d4a43c76
untracked_file_count: 1087
untracked_total_bytes: 10734067
observed_mtime_range: 2026-07-29T18:49:01+08:00 to 2026-08-07T22:10:03+08:00
tracked_changes_in_snapshot: 0
classification_policy: workspace/qa/runtime-artifact-classification-policy-1.3.0.yaml
inspection_contract: workspace/qa/quarantine-safe-inspection-contract-1.0.0.yaml
mutation_performed: false
bulk_delete_performed: false
automation_state_changed: false
investment_or_trading_effect: none
---

# 未追蹤 Artifact Inventory 與 Lifecycle 分類

## 結論

本次盤點確認工作樹有 1,087 個未追蹤檔案、約 10.7 MB，主要是歷史 Automation、QA、Release Preflight 與營運治理證據。這不是單一程式錯誤，也不能單靠檔名推定排程目前正在執行。

目前安全處置為：全部保留原地、零提交、零封存搬移、零刪除。原因是既有 Classification Policy 的 `safe_commit_permitted` 仍為 `false`，且要求 exact allowlist、Change Set、Scoped Audit、獨立 QA 與 Release Gate 後，才可決定 Active Artifact 是否納入提交。

## Aggregate Snapshot

本報告只保存 aggregate count 與安全 metadata，不列出逐檔路徑；這符合 Quarantine Safe Inspection Contract，避免輸出受保護 Evidence 的原始路徑或內容。

| 路徑群組 | 數量 | 大小（bytes） | 初步用途 | 目前建議 |
| --- | ---: | ---: | --- | --- |
| `workspace/release-preflight/` | 481 | 1,239,764 | Scenario、Trace、Manifest、Preflight Result | 混合類別；保留原地，僅 exact Release allowlist 可進 Scoped Audit |
| `workspace/qa/` | 290 | 5,890,226 | QA Evidence、Test Plan、Change Set、Lifecycle Policy | 混合類別；Quarantine 僅可安全索引，禁止讀取原文或 bulk stage |
| `workspace/automation/` | 144 | 327,396 | Control Plane、Snapshot、Run Ledger、Definition、Watchdog | 歷史／候選／生成物混合；不得由 `ACTIVE` 檔名推定 Runtime，保留原地 |
| `workspace/decision-impact-scans/` | 32 | 101,428 | 決策影響掃描 | Retained governance；保留並以新版本延伸，不覆寫或刪除 |
| `workspace/handoffs/` | 22 | 70,338 | Agent／QA 交接 | Retained governance；未列入本次 Plan 不提交 |
| `workspace/notifications/` | 18 | 38,107 | Outbox 與送達回執 | Retained operational evidence；不重送、不刪除 |
| `workspace/risk/` | 17 | 44,144 | Risk Snapshot／Decision | 保留證據；不得以 Git 清理取代 Risk／Broker 狀態核對 |
| `workspace/runs/` | 16 | 67,967 | Run Evidence | Retained immutable evidence；保留原地 |
| `workspace/live-readiness/` | 14 | 202,920 | Live Readiness 證據 | 保留原地；不得由檔案存在宣稱 `operational_ready` |
| `workspace/cost/` | 13 | 19,820 | AI Cost Observation | 保留，待正式 Audit／Lifecycle 管理 |
| `workspace/memory/` | 12 | 2,583,813 | Memory Index／Recall | 保留；不得因工作樹清理而刪除歷史索引 |
| `workspace/incidents/` | 7 | 20,534 | Incident／阻塞紀錄 | Retained governance；不可覆寫或刪除 |
| `workspace/decisions/` | 5 | 14,471 | Decision | Retained governance；以新 Decision／`supersedes` 延伸 |
| `workspace/portfolio/` | 4 | 10,440 | Portfolio Evidence | 保留；不以檔案狀態取代正式 Portfolio／Risk 工具 |
| `workspace/observations/` | 3 | 13,613 | 營運觀察 | 保留，待來源與用途核對 |
| `workspace/releases/` | 3 | 60,466 | Release Artifact | 保留；Frozen／Retired Artifact 不得原地改寫 |
| `workspace/research/` | 2 | 5,974 | Research Cycle | Retained research evidence |
| `workspace/signals/` | 2 | 15,043 | Signal Evidence | 保留；不可由其存在授予交易權限 |
| `workspace/checkpoints/` | 1 | 5,723 | Session Checkpoint | 保留，僅作導航，不取代活動 Context／Policy |
| `workspace/market-regimes/` | 1 | 1,880 | Market Regime Evidence | 保留，待正式來源鏈核對 |

## Policy Classification

依 `runtime-artifact-classification-policy-1.3.0` 與 `quarantine-safe-inspection-contract-1.0.0`，正式分類標籤的處置語意如下：

- `Active`：只有 exact allowlist、Change Set、Scoped Audit、獨立 QA 與 Release Gate 全部成立，才可提交。
- `Retained_immutable_or_qualified`：保留並版本化；不得覆寫歷史。
- `Retained_governance_not_current_change_set`：保留，但不混入目前工作提交。
- `Excluded_generated_runtime`／`Excluded_parallel_or_unproven`：保留原地，不 stage、commit、bulk delete、reset 或 rewrite。
- `Quarantined_safe_index_only`：只能使用安全 aggregate/index；不得輸出原始路徑、讀取內容、複製、提交或刪除。

本次只完成 aggregate triage，沒有宣稱 1,087 個檔案已通過逐檔正式分類。逐檔分類必須先建立新的 exact allowlist 與 Change Set，並由對應 Scoped Audit／獨立 QA 驗證。

## 目前處置矩陣

下表只針對盤點到的 1,087 個既有未追蹤 Artifact；本報告本身是治理紀錄，會另行版本化，不算入這 1,087 個檔案的處置數量。

| 處置 | 數量 | 本次是否執行 |
| --- | ---: | --- |
| 保留原地 | 1,087 | 是 |
| 立即提交 | 0 | 否；目前 `safe_commit_permitted: false` |
| 搬移至封存區 | 0 | 否；尚未有批准的封存目標與保留政策 |
| 刪除／bulk cleanup | 0 | 否；既有規則明確禁止以清理取得乾淨工作樹 |

## 重要觀察

- 8/7 的一筆 Control Plane Observation 記錄 `runtime_verified: false`、`new_risk_permitted: false`、`capital_effect: none`；這支持「這批檔案主要是驗證／治理證據」的判斷，但不單獨證明目前所有排程狀態。
- 既有 Policy 的 candidate release 已是 `retired`，且 `independent_qa_accepted: false`、`release_scoped_audit_passed: false`、`safe_commit_permitted: false`。因此不能因檔案看起來像 Active 或正式 Definition 就直接提交。
- 部分目錄已有歷史 Git 版本，但目前仍有新生成或未納入版本控制的 Artifact；這是 Artifact Lifecycle／Commit Boundary 尚未收斂的治理問題，不等於交易 Runtime 已失控。

## 尚未處理的事項

1. 建立後續 Release／Artifact 的 exact allowlist 與 Change Set。
2. 以 Scoped Audit 與獨立 Operational QA 判定哪些檔案可進 Git。
3. 對 `Excluded`、`Quarantined` 與 Retained 歷史證據建立明確保留／封存策略。
4. 只有在取得明確人類批准且完成上述 Gate 後，才討論 `.gitignore`、封存或刪除。

本報告不改變 Automation、Paper、Live、Risk、Broker、排程或交易狀態。
