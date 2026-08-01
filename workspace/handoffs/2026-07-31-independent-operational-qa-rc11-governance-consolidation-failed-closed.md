---
handoff_schema_version: 1
handoff_id: independent-operational-qa-rc11-governance-consolidation-failed-closed-20260731
created_at: 2026-07-31T22:45:49.5550251+08:00
analysis_as_of: 2026-07-31T22:45:49.5550251+08:00
timezone: Asia/Taipei
from: Independent Operational QA Agent
to:
  - Release Manager
  - Governance Owner
release_id: tmf-paper-rc-20260731-11
release_state: retired
assessment_kind: governance_classification_change_set_and_scoped_audit_boundary
assessment_result: failed_closed
release_qa_passed: false
automation_created: false
automation_enabled: false
automation_executed: false
risk_or_broker_called: false
paper_new_risk_authorization: false
canary_authorization: false
live_authorization: false
---

# RC11 治理整併邊界獨立 QA：failed closed

## Terminal 結論

本次僅驗收退役 RC11 的 Artifact 分類、Change Set 與 release-scoped Audit 安全邊界。
七個指定受測檔與 Audit Artifact 的 SHA-256、47 項 Active／Change Set 對等、Scope 自排除後
46 項安全檔案及其逐檔雜湊均通過；但 Inventory 宣告的工作樹 Snapshot SHA-256 無法由其
記載的命令與正規化敘述重現。此外，本次追查正規化來源時，查詢雖排除隔離目錄且未開啟
任何 raw trace 原文，仍讓 Retained Evidence 內引用的其他 raw trace 路徑文字出現在工具輸出，
違反 Policy 的 `path_disclosure: prohibited` 邊界。故治理邊界判定為 `failed_closed`。

這不是 Release QA `passed`，不會解除 GitHub Issue #2，不授予正式 Runtime、Canary、Paper
新風險或 Live 權限，也不改變 RC11 已退役及 RC9 Frozen、尚無 Operational QA Decision 的狀態。

## 導航與活動治理驗證

- Checkpoint 014 SHA-256：
  `7866cad29dbecd71b8c331e734018f6150172d7ff50a44c7487c7a45b15d6125`，只作導航。
- Git HEAD：`de52c0539d9f59c859f19df5b1ce5776d58a3f14`，與 Inventory 記錄相同。
- 活動 Context Selector、版本化 Context 與 current mirror 均通過雜湊驗證；Context SHA-256：
  `9cd68c6c843cedaa99d6691af74bcdc0d5e6bfa20396d7082249a1cf76d93cfa`。
- 本 Agent 未參與受測治理整併建置，未修改任何受測物、Issue、Registry、Release 或既有 Evidence。

## 指定 Artifact 雜湊

| Artifact | 實際 SHA-256 | 結果 |
| --- | --- | --- |
| Inventory 1.1.0 | `6afd2eaaa64fc1f66778e27f2cfde7e73c27caa4e99f532a7f2c650731a84de7` | passed |
| Classification Policy 1.2.0 | `3aa35a6f9bee7cd0becae82c1615cb5a3c4bfd83ba993b29bd72be9a19094ef7` | passed |
| RC11 Governance Change Set 1.0.0 | `9c13c59856123d4d95da94d1cfd2479ca7d8f9d0c96cb3651bff9c70b258fc30` | passed |
| RC11 Governance Audit Scope | `d8966212ed8d160fb6017060c2891828541c195a0a4a2dbc1ccf5d9c95f11ce0` | passed |
| 既有 RC11 failed-closed Handoff | `d827927d5bb8edca67b081a058576af7b1165812390168c36eedf57941e1e6e1` | passed |
| Registry Resolution Initial Scan | `24bb57a2d30674f8d7ffaffca1867b89992752710ceca3c151a53900bf0a3c28` | passed |
| Registry Resolution Post-sync Scan | `5313a0e24f93f5d9ea67288a0365d9526a177e62701ef018268de76b51a808f7` | passed |
| Scoped Audit Artifact | `52277939ad22e0d47b4f7c731c669b29505edb4f621dd42cc238dc8f08dcca45` | passed |

## Change Set、Scope 與格式驗證

- Inventory Active allowlist：47 項且無重複。
- Change Set：47 項且無重複；順序與內容均和 Active allowlist 完全相同。
- Audit Scope `safe_artifacts`：46 項且無重複；恰等於 Change Set 扣除 Scope 自身。
- Scope 內 46 個 SHA-256 全部與目前檔案相符。
- 全部指定 YAML／JSON 可解析；受測安全檔案均為嚴格 UTF-8、無 BOM、無 NUL。
- Change Set 未宣告 `.env` 路徑。Credential value pattern 掃描的一個初始命中經遮罩複核，
  是 `tools/REGISTRY.yaml` 內 Definition 路徑的 `sk-` 子字串誤判，不是秘密或憑證值；
  scoped secret boundary 的內容檢查本身通過。

## Scoped Audit 驗證

- Artifact：`audit-8738dc510934.json`，SHA-256 如上，`status: passed`。
- `declared_candidate_count: 47`、`audited_candidate_count: 46`、Scope 自身排除為 true。
- `global_audit_not_run: true`、`raw_quarantine_read: false`。
- `canary_eligible: false`、`new_risk: false`、`live_effect: none`、`authority_effect: none`。
- 指派資料預期的 CLI run ID 為 `ad974e1387574e468c6e54e84f0fd431`；Audit Artifact 本身未含
  `run_id` 欄位，且本次允許的安全紀錄範圍內未找到可獨立綁定該 ID 的 Receipt。因此只能驗證
  Artifact 身分、內容與雜湊，不能把該 run ID 關聯提升為 independently verified。

## 工作樹可重現性失敗

使用 Inventory 記載的命令
`git -c core.quotepath=false status --porcelain=v1 -z --untracked-files=all`，在不輸出個別路徑的
記憶體內重算得到：

| Primary class | 重算數量 | Inventory 數量 |
| --- | ---: | ---: |
| Active | 47 | 47 |
| Retained immutable／qualified | 230 | 230 |
| Retained governance not current Change Set | 49 | 49 |
| Excluded generated Runtime | 67 | 67 |
| Excluded parallel／unproven | 145 | 145 |
| Quarantined safe-index-only | 1 | 1 |
| Unclassified | 0 | 0 |
| 合計 | 539 | 539 |

雖然總數與全部 Primary class 數量吻合，依宣告的
`status XY | primary class | forward-slash path`、以 path 排序、LF 連接且無尾端 LF 重算的
Snapshot SHA-256 為
`7dcab09b9cc6fd0dc220e13bb4c827d405d143b49c18efdd2a56eb66a6a9cde0`，不等於 Inventory 的
`3284ccd6ba65b7cbf69afd387c08ed9d429421f8189977826d5d27fe062050c2`。此外，九項
`superseded_or_stale_bindings` 中只有八項存在於目前 status entries；Inventory 未說明該計數是
overlay 宣告數還是 status 子集數。故 `snapshot reproducible` 不成立，不能接受安全提交邊界。

## 隔離邊界 Incident

- 明確禁止的 `exact-ops-cli-lifecycle.json` 未被開啟、讀取、複製、刪除、改寫或提交。
- 任何 raw trace 檔案內容均未被開啟或讀取。
- 但一次為追查 Snapshot 正規化來源的廣域文字查詢，雖已排除 traces 目錄，仍從 Retained
  Evidence 的引用欄位輸出了其他 raw trace 路徑文字。此事件未洩露 token 或 raw content，
  但已違反 `path_disclosure: prohibited`，所以本次不能宣告 `raw_paths_listed: false`。
- 本 Agent 隨即停止擴大搜尋；未執行 107 項離線回歸，因它們無法修復上述治理邊界失敗，
  也不得冒充正式 Runtime Evidence。

## 權限與版本控制邊界

- 未建立、啟用或執行 Automation；未呼叫 Risk、Broker；未 Freeze、Canary、Paper 新風險或 Live。
- 本 Handoff 是本次唯一新增檔，且建立於既有 Change Set／Scope／Audit 之後；它不屬於已驗證的
  47 項候選，不得 stage、commit 或混入該 Change Set。
- 未修改或重跑既有不可變 Audit；全域 Audit 仍為 `unknown`。

## 唯一後續條件

由 Governance／Release Manager 建立新版本 Inventory、Change Set 與 Audit Scope，提供可機器重現且
明確定義 class label、排序與 overlay 計數的 Snapshot 演算法，並讓 QA 查核工具從來源層遮蔽所有
quarantine path 引用；重新執行 scoped Audit 後，再交由未參與修復的 Operational QA Agent 驗收。
