# Operational QA GitHub Issue 生命週期規則 1.0.0

## 決策

所有經 Operational QA 確認的 `failed`、阻擋放行的 `unknown`，以及可驗證的 QA Incident，
都必須以「一個根因一張 Issue」建立 GitHub Issue，並交由對應 Owner Agent 處理。

預期中的負向測試結果、已通過情境、純觀察或尚未建立 Evidence 的猜測不是缺陷；
若後續形成可驗證根因，再建立 Issue。多個測試症狀指向同一根因時只建立一張主 Issue，
其餘 Scenario 與 Evidence 都連結到該 Issue。

## 狀態機

```text
detected
→ deduplicated
→ issue_opened
→ owner_routed
→ remediation_in_progress
→ fix_ready
→ independent_qa
→ verified
→ closed
```

GitHub 無法寫入時只能停在 `pending_external_sync`；不得宣稱 `issue_opened`。
複驗失敗時回到 `remediation_in_progress`，更新原 Issue，不另開重複 Issue。

## 嚴重度

- `P0`：秘密／權限外洩、Live 或資金安全、可能送出未授權委託。立即停止新風險、升級告警。
- `P1`：阻擋 Canary、Paper 營運週期、告警送達、Runtime 完整性或 Release 放行。
- `P2`：必要功能缺陷，但不影響目前安全終態；排入下一個 Release。
- `P3`：文件、可維護性或非必要改善；保留 Backlog。

P0／P1 Issue 未經獨立 QA 關閉前，不得啟用受影響的 Canary、恢復新風險排程或宣稱
`operational_ready`。Issue 狀態不能覆寫 Risk Tool、Broker Tool 或既有 Release Decision。

## 必填欄位

- Release ID、根因鍵、嚴重度與目前安全終態
- 預期結果、實際結果與重現步驟
- 受影響的日盤、夜盤、跨午夜及其他 Session
- Scenario ID、去敏 Evidence 相對路徑與 SHA-256
- 是否阻擋 Canary、Paper、Live 或新風險
- Owner Agent、獨立 QA Agent 與關閉條件
- 修復 PR／Commit／新 Release 與獨立 QA Decision（取得後補入）

## 機密邊界

Issue、留言、標籤、PR、Handoff 與本地 Issue Record 均不得包含：

- `FINMIND_TOKEN`、`SHIOAJI_API_KEY`、`SHIOAJI_SECRET_KEY`
- Claim Token、Capability Token、Cookie、Authorization Header
- 個人帳號、Email、券商帳號或未去識別的通知內容
- 被標記為 quarantine、unsafe、non-qualifying 的 Trace 原文

疑似含秘密的 Evidence 只記錄隔離狀態與安全的 Evidence index SHA-256，不得讀出、複製或上傳。

## 分工與獨立性

- Operational QA Agent：產生 finding 與複驗結論，不修復受測內容。
- QA Issue Coordinator：去重、建立 Issue、路由、追蹤及保存連結，不修改受測內容。
- Owner Agent：修復、測試、提交 PR，不得自行放行或關閉。
- 獨立 Operational QA Agent：未參與修復，依 Frozen Plan 完整複驗。
- Governance／Release Manager：確認合併、QA、Audit 與 SHA 後關閉 Issue。

GitHub Assignee 是人類帳號時，Agent 責任以 `agent:*` 標籤及 Issue 內 `Owner Agent` 欄位表達，
不得虛構不存在的 GitHub Agent 帳號。

## 關閉條件

以下全部成立才能關閉：

1. 修復 PR 已合併且 Commit SHA 可驗證。
2. 修復後新 Release 或版本化輸入已建立，Frozen Release 未被原地改寫。
3. 未參與修復的 QA Agent 完成全量回歸，不只重測原失敗案例。
4. QA Decision 為 `passed`，相關 Audit、Secret Scan 與事件鏈均通過。
5. GitHub Issue 與 `workspace/qa/issue-links/` 記錄一致。

## Frozen RC9 相容性

`tmf-paper-rc-20260731-9` 已凍結的 QA Agent、Skill、Workflow 與 Evidence Rule 不得修改。
RC9 正式 QA 仍依 Frozen Plan 執行；其 Terminal finding 由 QA Issue Coordinator依本規則登錄。
本規則與新 Skill 必須納入下一個 Release 的綁定與獨立 QA，不得回填到 RC9。
