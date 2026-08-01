---
decision_id: rc14-independent-audit-receipt-failure-and-retirement-20260801
created_at: 2026-08-01T17:00:00+08:00
owner: AI Hedge Fund Manager / Release Manager
status: approved_in_progress
decision_type: operational_release_failure_retirement
impact_scan_status: in_progress
unresolved_items: 4
---

# RC14 獨立 Audit 收據失敗，退役並改由新 Release 驗證 Report 1.28.0

## 決定

獨立 Operational QA 對 `tmf-paper-rc-20260801-14` 重跑同一 Schema 3 scoped Audit 時，Report
使用 deterministic Artifact 路徑，但 Artifact 內容綁定新的 `run_id` 與 `created_at`，因此與 Owner
既有 Artifact 發生 `report_conflict`。獨立 run 沒有產生自己的原生 Audit Artifact，判定為
`failed_closed`。

RC14 已 Frozen，且其 127 個 Binding 綁定修復前 Report Tool；不得原地修改 Manifest 或置換雜湊。
Release Manager 必須退役 RC14，Report Owner 修復後由 Release Workflow 產生全新 ID。

## Owner 修復候選

- Report 版本升為 `1.28.0`。
- 每次 release-scoped Audit 呼叫使用 `audit_identity_sha256 + run_id` 產生唯一不可變 Artifact；相同
  Scope 仍保留穩定 `audit_identity_sha256`。
- 新增同一輸入連續執行兩次的回歸斷言，要求路徑、`run_id` 與 Artifact 各自唯一，Audit Identity
  相同。
- Targeted regression 與完整 Ops／Report／Operational Cycle E2E 113/113 通過。

## 安全邊界與後續 Gate

- 不建立或啟用 Automation，不執行 Runtime QA，不呼叫 Risk／Broker，不允許 Canary、Paper 新風險
  或 Live。
- GitHub Issue #5 維持 open；Owner 只能修復與留言，不能自行關單或放行。
- 新 Release 必須重新派生 Contract、Prompt、Definition、Scenario、Builder Trace、Preflight、
  Release Manifest、事前獨立 QA Plan 與 scoped Audit。
- 必須由未參與修復的獨立 QA 連續取得自己的 scoped Audit Artifact，才能接受離線治理邊界。
