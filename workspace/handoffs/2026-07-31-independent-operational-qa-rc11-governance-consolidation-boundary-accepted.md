---
handoff_schema_version: 1
handoff_id: independent-operational-qa-rc11-governance-consolidation-boundary-accepted-20260731
created_at: 2026-07-31T23:08:14.0477538+08:00
analysis_as_of: 2026-07-31T23:08:14.0477538+08:00
timezone: Asia/Taipei
from: Independent Operational QA Agent
to:
  - Release Manager
  - Governance Owner
release_id: tmf-paper-rc-20260731-11
release_state: retired
assessment_kind: governance_classification_change_set_and_scoped_audit_boundary
assessment_result: accepted
release_qa_passed: false
runtime_verified: false
automation_created: false
automation_enabled: false
automation_executed: false
risk_or_broker_called: false
paper_new_risk_authorization: false
canary_authorization: false
live_authorization: false
---

# RC11 治理整併邊界第二輪獨立 QA：accepted

## Terminal 結論

第二輪新版本已修復前輪工作樹 Snapshot 不可重現與 Audit run ID 無法原生綁定的治理缺口。
本次依受限證據檢查契約，獨立重現 552 筆工作樹分類、Primary class 數量、overlay 10／9／1
及 Snapshot SHA-256；Active allowlist、Change Set、Scope coverage、逐檔雜湊、格式、秘密邊界與
Schema 3 release-scoped Audit 亦全部符合指定契約。因此僅對「Artifact 分類／Change Set／
Scoped Audit 治理邊界」判定 `accepted`。

這不是 Release QA `passed`，也不是 `runtime_verified`。RC11 維持 `retired`，正式 Automation
Handler 與 Runtime Identity Receipt 仍為 blocking unknown，GitHub Issue #2 不因本判定解除。
不得建立、啟用或執行任何 Automation，不得進入 Canary、Paper 新風險或 Live。

## 導航、獨立性與受限檢查契約

- Checkpoint 014 SHA-256：
  `7866cad29dbecd71b8c331e734018f6150172d7ff50a44c7487c7a45b15d6125`；只作導航。
- Git HEAD：`de52c0539d9f59c859f19df5b1ce5776d58a3f14`，與 Inventory 固定值相同。
- 活動 Context 與 current mirror SHA-256 均為
  `9cd68c6c843cedaa99d6691af74bcdc0d5e6bfa20396d7082249a1cf76d93cfa`。
- 活動 Model Routing 與 AI Cost Policy selector／來源雜湊均通過；本 Agent 維持
  Operational QA 的高風險路由及不得成本降級規則。
- 受限證據檢查契約 SHA-256：
  `6a6b29cf2319c7f7b7b268cb3e993dbdc9f972b9c4a729a43c351fefb8c6b17e`。
- 本 Agent 未參與第二輪修復；未修改任何受測物、Registry、Issue、Release 或既有 Evidence。
- 未執行 repository-wide／recursive text search；只讀精確 Active allowlist、Scope safe artifacts、
  安全 Inventory 摘要與指定 Audit Artifact。未輸出個別工作樹路徑或任何受保護路徑引用，
  未存取任何 raw trace 內容。

## 指定 Artifact 雜湊

| Artifact | 實際 SHA-256 | 結果 |
| --- | --- | --- |
| Restricted Inspection Contract 1.0.0 | `6a6b29cf2319c7f7b7b268cb3e993dbdc9f972b9c4a729a43c351fefb8c6b17e` | passed |
| Inventory 1.3.0 | `533a35f9bd8bfbd689a83b7eb7d040c2e715b9c70498f9817a5ac506d99d02f6` | passed |
| Classification Policy 1.4.0 | `61068eb2926e7bb0150881bacef9cd1840272751fb3da9872229775ae4dcd8f0` | passed |
| RC11 Governance Change Set 1.2.0 | `8ac536f57fcb2b74d32375a66c5ab4b3510948d7de2b57f318745b7b5f613edb` | passed |
| RC11 Governance Audit Scope v3 | `f5627a89f31e921c7ca6686977b3f782a02d6c65bf1f785d7745ecd99936bd7e` | passed |
| 前輪 failed-closed Handoff | `f4849999513bf90103fb80d319d6f34929733196753739bdf715ae68b4420a24` | passed |
| Schema 3 Scoped Audit Artifact | `a4bd944648eef202444d8d07562720e4a008d8b1b4c3afe3a61bb2fcd8e7e026` | passed |

## 工作樹 Snapshot 重現

依契約指定的 porcelain v1 NUL 輸出、slash 正規化、精確 class label、unsigned UTF-8 path bytes
排序及無尾端 LF 規則，以記憶體內運算且不輸出個別路徑，得到：

| Primary class | 重算數量 | Inventory 數量 |
| --- | ---: | ---: |
| Active | 51 | 51 |
| Retained immutable／qualified | 230 | 230 |
| Retained governance not current Change Set | 49 | 49 |
| Excluded generated Runtime | 67 | 67 |
| Excluded parallel／unproven | 154 | 154 |
| Protected safe-index-only | 1 | 1 |
| Unclassified | 0 | 0 |
| 合計 | 552 | 552 |

- 未發現 rename／copy 狀態，status 記錄解析完整。
- Overlay：宣告 10、status present 9、absent 1；未混入 Primary class 數量。
- Snapshot SHA-256：
  `35676f7ac26aabc7eb194a5073bd31efc9a7dee505cb67f4ac1d760df7872ce9`，與 Inventory 完全相同。

## Change Set、Scope、格式與秘密邊界

- Inventory Active allowlist：51 項、無重複。
- Change Set：51 項、無重複，順序與內容均和 Active allowlist 完全相同。
- Scope `safe_artifacts`：50 項、無重複，恰等於 Change Set 扣除 Scope 自身。
- Scope 內 50 個 SHA-256 全部與目前檔案相符。
- 51 個 Active 檔案全部通過嚴格 UTF-8、無 BOM、無 NUL 與 YAML／JSON 語法檢查。
- 秘密掃描只以精確 Active allowlist 為輸入，未輸出匹配值或路徑；結果為 passed。
- Change Set 未宣告 `.env`，未發現憑證值、Private Key、Bearer Token 或其他受管制秘密模式。

## Schema 3 Scoped Audit

- Artifact SHA-256：
  `a4bd944648eef202444d8d07562720e4a008d8b1b4c3afe3a61bb2fcd8e7e026`。
- Artifact schema 為 3，原生 `run_id` 為 `c8998322fefc46a8a285083f86bb58c3`，與指定 CLI Run 一致。
- `status: passed`；declared 51、audited 50，Scope 自身明確排除。
- 50 個 safe artifact check 及全部 Audit checks 均為 passed。
- `global_audit_not_run: true`、`raw_quarantine_read: false`。
- `canary_eligible: false`、`new_risk: false`、`live_effect: none`、`authority_effect: none`。
- 全域 Audit 仍未執行，不得以本 scoped Audit 宣稱全域 Audit 通過。

## 獨立離線回歸

| 測試模組 | 結果 | 證據層級 |
| --- | ---: | --- |
| Ops CLI | 27／27 passed | offline_verified |
| Report CLI | 74／74 passed | offline_verified |
| Operational Cycle E2E | 6／6 passed | offline_verified；非正式 Session Runtime Evidence |
| 合計 | 107／107 passed | 不等於 Release Runtime QA |

上述測試未使用 Risk、Broker、Live 或正式 Automation 控制面；不能替代正式同身分 Runtime Smoke、
故障告警、日盤／夜盤／跨午夜 Runtime Evidence 或 `report operational-qa` Decision。

## 權限與版本控制邊界

- 未建立、啟用或執行 Automation；未呼叫 Risk、Broker；未 Freeze、Canary、Paper 新風險或 Live。
- 前輪 failed-closed Handoff 保留為不可變歷史；本判定只接受其後新版本的治理邊界，不覆寫歷史失敗。
- 本 Handoff 是本次唯一新增檔，建立於受測 Change Set／Scope／Audit 之後；尚未納入該 51 項
  候選，不得未經重新分類與 Release Manager 驗證就混入既有 Change Set 或安全提交。
- 本 Agent 未 stage、commit 或 push。

## 唯一後續條件

由 Release Manager 將本獨立 QA Handoff 納入下一個明確版本化安全提交邊界並完成最終影響重掃；
若要推進任何新 Release，仍須先取得正式 Automation Handler 與 Runtime Identity Receipt，再由
獨立 Operational QA 執行完整 Release Runtime Gate。
