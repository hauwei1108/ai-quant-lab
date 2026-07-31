---
name: manage-qa-findings
description: 將 Operational QA、回歸測試或 Release Gate 發現的 failed／blocking unknown 根因去重後建立 GitHub Issue，依嚴重度與領域分派修復 Agent，追蹤修復 PR，並交由未參與修復的 QA Agent 複驗。用於 QA 結束、Incident 分流、修復交接、Issue 關閉或 Release 放行前的缺陷追蹤。
---

# 管理 QA 問題

## 必讀

先完整讀取：

- `rules/operational-qa-issue-lifecycle-1.0.0.md`
- `rules/qa-issue-routing-1.0.0.yaml`
- `workflows/governance/qa-finding-issue-lifecycle.md`
- 對應 QA Decision、Incident、Result 與 Evidence index

若任務涉及 Frozen Release，先執行 `ops release verify`；不得修改受綁定輸入。

## 流程

1. 只接受 QA 判定為 `failed`、blocking `unknown`，或可驗證 Incident 的實際缺陷。
2. 依根因去重；多個症狀屬同一根因時建立一張主 Issue，並列出所有受影響情境。
3. 先查詢同 Release、根因鍵與 Evidence SHA-256 的既有 Issue：
   - 已存在：補充新 Evidence，不建立重複 Issue。
   - 不存在：依 `.github/ISSUE_TEMPLATE/qa-finding.yml` 建立 Issue。
4. Issue 只能引用去敏的 Repository 相對路徑、SHA-256、Release ID、Scenario ID 與 Commit SHA。
   禁止貼入秘密、個資、Claim Token、原始 Capability Token、未隔離 Trace 內容或完整帳號。
5. 依 `rules/qa-issue-routing-1.0.0.yaml` 設定嚴重度、Owner Agent 與獨立 QA 路由。
6. 建立 `workspace/qa/issue-links/<release_id>-<root_cause_key>.yaml`，記錄 Issue URL、狀態與 Evidence。
7. P0／P1 立即保持 `failed_closed` 並交付 Owner Agent；P2 排入下一個 Release；P3 留在 Backlog。
8. Owner Agent 只能提出修復與驗證資料，不得關閉 Issue 或放行自己的變更。
9. 修復後建立新 Release 或合格的版本化修復輸入，由未參與建置的 Operational QA Agent執行完整回歸。
10. 只有修復已合併、獨立 QA 通過、Audit 通過且 Git SHA 可核對，Release Manager 才可關閉 Issue。

## 外部能力失效

GitHub App、Connector 或 CLI 無法查詢／寫入時：

- 建立本地 Issue Record，狀態設為 `pending_external_sync`。
- P0／P1 不得進入 Canary、恢復新風險排程或宣稱 `operational_ready`。
- 不得用 Handoff、聊天文字或本地檔案冒充 GitHub Issue 已建立。

## 獨立性

- QA Agent 可提出 finding、Evidence 與複驗結論，不得修復受測內容。
- QA Issue Coordinator 可去重、開 Issue、路由及追蹤，不得修改受測內容或作出放行。
- Owner Agent 可修復，不得選擇複驗者、降低驗收門檻或自行關閉 Issue。
- Release Manager 只在獨立 QA 與 Tool Gate 通過後關閉 Issue。
