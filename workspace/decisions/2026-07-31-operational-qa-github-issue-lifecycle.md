# Operational QA 問題採 GitHub Issue 閉環管理

- `decision_id`: `operational-qa-github-issue-lifecycle-20260731`
- `decided_at`: `2026-07-31T15:25:41.9071169+08:00`
- `decided_by`: `AI Hedge Fund Manager`
- `status`: `approved_pending_propagation`
- `impact_scan_status`: `blocked`

## 決策

所有經 QA 確認的 `failed`、阻擋放行的 `unknown` 與可驗證 QA Incident，均須依根因建立
GitHub Issue，並分派對應 Owner Agent修復。修復者不得驗收或關閉自己的 Issue；
必須由未參與修復的 Operational QA Agent複驗，最後由 Governance／Release Manager關閉。

## 邊界

- 一個根因一張 Issue，多個症狀合併追蹤。
- Issue 不得包含秘密、Token、個資或 quarantine Trace 原文。
- P0／P1 未關閉前維持受影響 Release `failed_closed`。
- 本決策不增加資金、Risk、Broker、Paper或Live權限。
- Frozen RC9 不原地修改；本流程由外部 Coordinator處理 RC9 Terminal finding，並自下一Release起綁定。

## 影響掃描

- 初始掃描：`workspace/decision-impact-scans/operational-qa-github-issue-lifecycle-20260731-initial.yaml`
- 同步前重掃：`workspace/decision-impact-scans/operational-qa-github-issue-lifecycle-20260731-pre-external-sync.yaml`
- 目前阻塞：
  - 私有 Repository 的 GitHub Issue 寫入能力在本執行環境不可用，六筆記錄維持`pending_external_sync`。
  - 全域`report audit`命中RC8已知且依規定不得刪改的105筆UTF-16 quarantine Evidence。
- 完成GitHub同步並取得合格Audit後，再建立最終固定點掃描；在此之前不宣稱本決策完整生效。
