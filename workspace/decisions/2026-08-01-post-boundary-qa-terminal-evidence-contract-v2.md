---
decision_schema_version: 1
decision_id: post-boundary-qa-terminal-evidence-contract-20260801-v2
decision_type: governance
decision_kind: post_boundary_qa_terminal_evidence_contract_adoption
created_at: "2026-08-01T12:43:00.1125661+08:00"
owner: Governance / Release Manager
status: approved
impact_scan_status: completed
unresolved_items: 0
authority_effect: none
risk_approval: false
execution_authorization: false
release_qa_passed: false
runtime_verified: false
global_audit_verified: false
automation_enabled: false
canary_authorization: false
paper_new_risk_authorization: false
live_authorization: false
related_github_issue: 7
contract:
  path: workspace/qa/post-boundary-qa-terminal-evidence-contract-1.0.0.yaml
  sha256: c3da8257762fd3cb29ceeae4e624867503ecdce6d48aff5fc5de848edf53bc28
independent_qa_handoff:
  path: workspace/handoffs/2026-08-01-independent-operational-qa-post-boundary-terminal-evidence-governance-boundary-accepted-v2.md
  sha256: 30222a3db5d2de0a0ea89dc4a4eb3023e8618bbf24eeb7ba4c843af988a8e1af
supersedes_failed_candidate:
  path: workspace/decisions/2026-08-01-post-boundary-qa-terminal-evidence-contract.md
  sha256: ad43e06e74b1920f32ce44a354602af1a007f7c220be29489429524dcc330dcd
  reason: yaml_timestamp_serialization_only
---

# 採納 post-boundary QA Terminal Evidence 契約（v2）

## 決定

採納 `post-boundary-qa-terminal-evidence-1.0.0` 作為治理提交的窄化終端證明規則：

1. Change Set、Inventory、Scope 與 Schema 3 Scoped Audit 是獨立 QA 的受測輸入。
2. 獨立 QA Handoff、Release Manager Decision、最終 Decision Impact Scan 與 Terminal Bundle
   是受測邊界後生成的證明輸出，不得回頭修改或重新分類為原受測輸入。
3. 只有 `report governance-bundle-verify` 對全部精確雜湊、時間順序、角色分離、零未解項目與
   零權限語意通過，且確認不產生 Repository Artifact，才可進入範圍化 Git commit。
4. 任一受測候選於 Audit 後變動、任何終端證明漂移、出現額外 staged path，或 verifier 產生新
   Repository Artifact，立即重新開啟邊界並 fail closed。

本 v2 決定只修正前一份失敗候選的 YAML 時間序列化，並改綁獨立 QA v2 Handoff；舊候選保持
不可變且不納入提交。

## 不變的安全邊界

本決定只解除「QA 證明輸出必須再次成為下一輪 QA 輸入」造成的無限遞迴，不降低任何實質 Gate。
它不代表 RC11 Release QA、Runtime、全域 Audit、Operational Ready、Canary、Paper 新風險或 Live
通過，也不提供 Automation、Risk 或 Broker 權限。RC11 維持 `retired`；正式 Handler／Runtime
Identity、全域 Audit、故障告警及日盤／夜盤／跨午夜 Release QA 仍須在全新 Release 完成。

## 驗證依據

- 獨立 Operational QA 對治理邊界判定 `accepted`，並獨立重現 109／109 離線回歸。
- Schema 3 Scoped Audit `passed`，但明確為 `global_audit_not_run: true`。
- 受測 Change Set 65 項、Scope 64 項；基準 Snapshot 618 項全部分類，`unclassified: 0`。
- 原始 protected／raw trace 未被讀取或輸出。
