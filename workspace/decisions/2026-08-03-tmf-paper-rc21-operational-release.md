---
decision_schema_version: 1
decision_id: tmf-paper-rc21-operational-release-20260803
created_at: "2026-08-03T02:55:00+08:00"
owner: Governance Release Manager Agent
status: blocked
decision_type: operational_release_gate
impact_scan_status: blocked
unresolved_items: 3
authority_effect: none
investment_decision: false
risk_approval: false
execution_authorization: false
paper_expansion_permitted: false
live_effect: none
---

# RC21 架構收斂後的營運 Release Gate

## 決定與授權邊界

使用者已同意建置；本決定只記錄 RC21 的候選 Release、離線驗證、獨立 Operational QA 與 fail-closed 放行結果，不授權啟用正式 Automation、Canary、Paper 新風險、Risk、Broker、Simulation 或 Live。

RC21 是針對架構收斂後版本建立的新 Release。RC20 的候選 Definition 綁定不足，未被修補或重用；RC21 重新建立完整 140 項 scoped audit candidate set，並維持 Frozen Release 不可回填。

## 已完成

- RC21 Release 已 Freeze；ops release verify 與 ops release diff 均為零漂移，Release fingerprint 與 QA Plan 綁定一致。
- Builder Preflight 32/32 通過；Frozen Plan 覆蓋 day、night、cross_midnight，且所有權限聲明為零。
- Release-scoped Audit 通過：140 項宣告候選中實際稽核 139 項（排除 Scope 自身），32 條 qualified native Trace 全部通過；此結果不等同正式 Runtime。
- Ops health、DB schema、event chain 與 post-plan offline preflight 通過。
- 獨立 Operational QA Decision 為 unknown／rejected，can_enter_canary=false、can_be_operational_ready=false。

## 未解除項目

1. RC21 正式 Automation 控制面尚未建立，沒有可驗證的同身分 Runtime Smoke、Cycle／Claim／Heartbeat／Terminal、Outbox 與 post-runtime PAUSED 原生收據。
2. 故障注入、獨立告警、day／night／cross_midnight 正式 Runtime E2E 未驗證；離線 replay 不得代替這些證據。
3. 全域 report audit --cycle 2026-08-03 仍有 124 項既有完整性 failure；Release-scoped Audit 通過不會覆蓋全域 Audit。

## 不可執行的動作

在上述項目未全部以同一 Frozen Release／同一 Frozen Plan 的原生證據解除前：

- 不得呼叫 ops release activate-canary 或 promote-operational-ready。
- 不得建立或擴大 Paper 新風險，不得呼叫 Market、Portfolio、Risk、Broker、Simulation 或 Live。
- 不得修改 RC21 Frozen manifest、Frozen Plan、既有 immutable evidence，亦不得把離線證據改標為 Runtime。

## 主要 Evidence

- Release：workspace/releases/tmf-paper-rc-20260803-21.yaml，SHA-256 6c96549e711f910943ab126f839e3eb6fd58db5c231fb7afc082710dd9ff6be9
- Frozen QA Plan：workspace/qa/test-plans/operational-qa-plan-16f36dbc4a5b521611eb.json，SHA-256 6185999437d50b58c5fba81fda7d6280db2c17223f60149c3c74c12f37fa4d2a
- Scoped Audit：reports/audit/release-scoped/tmf-paper-rc-20260803-21/2026-08-03/audit-85c76d444402-3cdd76760294.json，SHA-256 bffc74ee32df29b05137709a5ec0bdc390be7220b234940195202b1aad180c6a
- QA Result v2：workspace/qa/results/tmf-paper-rc-20260803-21-independent-operational-qa-result-v2.yaml，SHA-256 de962a08cb149a43cc16d87f00dddff37159464312e9f1304e90cf5b4f23616c
- QA Decision：workspace/qa/decisions/operational-qa-decision-673589a70dc77f322799.json，SHA-256 d95f95b3d19955a141afbec7150e0e3ba9784682ba26260c973fe957c55a71e6
- Global Audit：reports/audit/2026-08-03/audit-e329e128e81f.json，SHA-256 a54c96b157c9e8f7dce14e0335c4f31aea03062139dda5cd53dc3357665099f7
