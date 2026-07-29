---
decision_id: postmarket-platform-contract-remediation-20260729
created_at: 2026-07-29T20:29:03+08:00
analysis_as_of: 2026-07-29T20:29:03+08:00
owner: AI Hedge Fund Manager
status: approved
decision_type: platform_contract_remediation
impact_scan_status: completed
unresolved_items: 0
---

# 盤後平台契約修復

## 決定

依基金經理人於 2026-07-29 的「那就需要修正」授權，修復五項不改變投資、風控、
券商、資金、排程或模型權限的平台問題：

1. 將 Report Tool 的營運測試完整隔離 Automation Watchdog 與 Control Plane 根目錄。
2. 移除 `automation-run --phase terminal` 對未使用之 `--scheduled-at` 的強制要求，
   改由已驗證的 Start Ledger 唯一決定預定時間，並同步 CLI／Workflow 文件。
3. 將 Alert 輸入嚴重度 `major` 正規化為正式值 `major_anomaly`，避免因語彙別名
   產生無計畫重試；Outbox 一律保存正式值。
4. 對未來 Alert 中的 Report Tool／測試來源證據，在建立 Outbox 時封存雜湊綁定的
   不可變快照；既有快照政策生效前的同類歷史告警保留為非阻塞可見缺口，不能假裝
   成目前來源。
5. Memory Audit 將 Index 的格式、時間安全與權限標記視為阻擋；來源後續漂移只保留
   為可見的非阻塞索引過期。Memory Recall 在使用任何索引前仍必須重新驗證來源並
   fail-closed。

## 時間序列

- `analysis_as_of`：2026-07-29T20:29:03+08:00。
- 已驗證的歷史事件：日盤 `operational_not_ready`（19:37）、測試隔離失敗（19:49）
  與盤後 AI Cost 硬閘門拒絕（19:52）。
- 這是平台修復，不建立新風險、不變更 Paper／Live 狀態，也不推定任何未來排程已執行。

## 邊界

歷史 AI Cost Report 的 `unplanned_retries_exceeded` 必須保留，不得以改寫、
Supersession 或降低門檻使其消失。此次修復只消除造成兩次無計畫重試的 CLI 契約
不一致；不改變 Cost Policy 的硬上限與 Audit 對該歷史違規的判定。

## 決策影響掃描

- 初次掃描：[2026-07-29-postmarket-contract-remediation-initial.yaml](../decision-impact-scans/2026-07-29-postmarket-contract-remediation-initial.yaml)
- 需要同步：Report Tool、CLI 文件、Automation 驗證 Workflow、測試、Registry 雜湊、離線發佈驗證。
- 不需修改：活動 Context／Selector、風控／券商契約、策略與生命週期、Automation 時間表、通知收件設定、模型與成本政策。
- 第二次掃描：[2026-07-29-postmarket-contract-remediation-final.yaml](../decision-impact-scans/2026-07-29-postmarket-contract-remediation-final.yaml)。
- 第二次掃描新增兩個完整性面向：不可變 Alert 的可變來源快照，以及最新 Memory Index 與歷史快照的稽核邊界；兩者均已納入修復與回歸測試。
- 固定點結果：所有由本決定引入的更新均已完成，`unresolved_items: 0`。最後全量
  回歸為 285 項通過；Audit 沒有本決定造成的新阻擋。Audit 仍保留一筆既有
  `unplanned_retries_exceeded` AI Cost 硬閘門違規，這使營運發佈維持阻擋，不能被
  本平台修復取代或掩蓋；本次未啟用或修改任何 Automation。
