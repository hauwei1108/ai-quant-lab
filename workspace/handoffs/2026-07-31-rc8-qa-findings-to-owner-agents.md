# RC8 QA 根因交付 Owner Agents

- `created_at`: `2026-07-31T15:25:41.9071169+08:00`
- `source_release`: `tmf-paper-rc-20260731-8`
- `source_decision`: `unknown / failed_closed`
- `candidate_fix_release`: `tmf-paper-rc-20260731-9`
- `candidate_fix_commit`: `df38142b43fd19ad31e17eeb9eafbf90ee220230`
- `independent_qa_status`: `pending`
- `github_sync_status`: `pending_external_sync`

## 路由

| 根因 | 嚴重度 | Owner Agent | 目前階段 |
|---|---:|---|---|
| 正式 Automation 身分、Registry與工作目錄不可驗證 | P1 | platform-operations | fix_ready／待RC9獨立QA |
| 重複Claim未形成單一Winner與安全衝突 | P1 | platform-operations | fix_ready／待RC9獨立QA |
| SQLite、Report與Audit缺少原生故障處理器 | P1 | platform-operations | fix_ready／待RC9獨立QA |
| 缺少合格回歸收據且Audit失敗 | P1 | platform-operations | fix_ready／待RC9獨立QA |
| UTF-16收據與Token邊界缺陷 | P0 | platform-operations | fix_ready／待RC9獨立QA |

## 交付規則

- RC8保持`failed_closed`，不得原地修補。
- 候選修復已在RC9，但只有今晚正式獨立QA通過後才可標記`verified`。
- GitHub Issue尚未完成外部同步前不得標記`issue_opened`或關閉。
- Owner Agent不得自行驗收或關閉；最終由Governance／Release Manager核對QA、Audit與Git SHA。
- 不得讀取、複製、提交或重述RC8 quarantine Trace及其中任何Token。
