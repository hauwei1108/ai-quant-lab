# QA Finding → GitHub Issue → 修復 → 獨立複驗 Workflow

## 觸發條件

- Operational QA Decision 為 `failed` 或阻擋放行的 `unknown`。
- QA Incident、回歸或 Release Gate 產生可驗證缺陷。
- 既有 Issue 收到新的修復、回歸或 Evidence。

## 步驟

1. 讀取 `rules/operational-qa-issue-lifecycle-1.0.0.md` 與
   `rules/qa-issue-routing-1.0.0.yaml`。
2. 驗證 Release、Decision、Incident、Result 與 Evidence SHA-256；疑似含秘密或 quarantine
   的檔案不得開啟，只引用安全索引。
3. 建立穩定 `root_cause_key`，搜尋相同 Release、根因鍵、Scenario 與 Evidence SHA 的既有 Issue。
4. 合併同根因症狀；每個不同根因建立一張 GitHub Issue。
5. 依嚴重度、類別、Session 與 Owner Agent 填寫 Issue；建立
   `workspace/qa/issue-links/<release_id>-<root_cause_key>.yaml`。
6. GitHub 寫入失敗時保留 `pending_external_sync`，記錄失敗原因；P0／P1 維持 `failed_closed`。
7. 對 P0／P1 立即交付 Owner Agent；P2 加入下一 Release；P3 留在 Backlog。
8. Owner Agent 在分支或 PR 提出修復、完整測試與 Decision Impact Scan，不得修改 Frozen Release。
9. 指派未參與建置或修復的 Operational QA Agent建立新 Frozen Plan並執行全量複驗。
10. Release Manager核對 PR merge、Commit、Release、QA Decision、Audit、Secret Scan與遠端SHA。
11. 全部通過才關閉 Issue並更新本地 Issue Record；任一失敗或未知即保持開啟。
12. 執行最終 Decision Impact Scan，直到 `unresolved_items: 0`。

## GitHub 不可用

Issue 寫入是必要外部同步，不得以聊天、Email、Handoff或本地 YAML 冒充。
建立 `pending_external_sync` 後可繼續不增加風險的本地診斷與修復，但 P0／P1 不得放行。

## GitHub Issue 更新原則

- 新 Evidence 或複驗結果更新原 Issue，不重開。
- Issue Body 保持穩定摘要；時間序列、PR與 QA Decision 以留言追加。
- 不在 Issue 貼出任何原始秘密、Token或被隔離 Trace。
- Owner Agent完成修復時只標記 `fix_ready`；由 Release Manager在獨立 QA 通過後關閉。
