---
gap_id: live-readiness-explicit-context-selector-20260728
created_at: 2026-07-28T07:01:30+08:00
reported_by: Validation Agent
workflow: workflows/live/readiness.md
step: report live-readiness確定性驗證
status: open
---

# 缺少的 Tool 能力

`report live-readiness`雖接受明確的`--context`參數，仍強制要求該Context同時是全域`active-task.yaml`選取且與`current-task.yaml`相同的Context。

## 需要的 CLI 契約

- 當使用者或Automation明確指定且通過SHA-256驗證的版本化Experimental Paper Context時，`report live-readiness --context`應只驗證該Context及其引用，不要求它覆寫並行作業的全域Selector。
- 輸出須明確記錄Context來源是`explicit_versioned_context`或`active_task_selector`。
- 仍須維持跨Context隔離、成員唯一性、Protocol、Strategy State及全部Evidence SHA-256檢查。

## 為何阻塞

本次夜盤Context與Protocol雜湊正確，Assessment schema 3、目標唯一性、六個Evidence Domain、全部Evidence雜湊及`insufficient_evidence`結論均通過。Tool只因全域Selector正指向同時運行的日盤Context而拒絕。

若為通過Tool而切換`active-task/current-task`，會干擾並行日盤Context並違反不得混用或覆寫同時運行Context的治理規則。因此本次夜盤Live Evidence只能保留為Agent Assessment及`verified: false`的Report結果，不得進入`strategy recommend-live`。

## 不可採用的繞過方式

- 不切換全域Selector來迎合單次夜盤Report。
- 不把日盤Context當成夜盤策略Evidence。
- 不手工把Report結果改成`verified: true`。
- 不在本次投資作業中臨時修改Report CLI。

## 建議建立順序

1. 另開平台開發任務，讓Report CLI遵守明確版本化Context優先規則。
2. 增加日盤與夜盤Context並行的回歸測試。
3. 修復後重跑本Assessment、Report Audit與Decision Impact Scan。
