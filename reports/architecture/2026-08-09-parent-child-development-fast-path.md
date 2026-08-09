# 父子任務 Development Fast Path 與 Artifact 清理報告

## 結論

後續小型開發改為單輪 Fast Path：Terra 作為共享 Seam／Runtime 的主要實作者並同時完成目標測試；Luna 只承接可獨立的 Oracle／Golden、有界模組或里程碑 Review；父 Thread 每批只做一次 fan-in，最多退回原子任務做一次有界修正。完整 tests、雙軸 Review、Repository Audit、治理定稿與 Git 同步只在 Milestone 集中一次執行。

## Artifact 處理結果

- 4 個可重建 `__pycache__` 已刪除：9 檔、554,289 bytes；不可直接復原，但可由 Python 自動重建。
- 1,087 個未追蹤 Workspace Artifact 曾在一次可回復診斷中暫時移到 Repository 外；沒有保存逐檔 manifest，因此此操作只列為非權威診斷觀察，不作為 Milestone 或 Release Evidence。
- 移出後 Repository Audit 出現 16 個 blocking failures，涉及通知 Evidence、Memory Recall 與成本治理完整性，因此依安全停止條件全部還原。
- 還原後 Audit 回復 2,752 checks、0 failures；永久刪除的歷史 Evidence 為 0。

既有 Artifact Policy 本來就要求保留這些歷史檔案；診斷結果只補充顯示目前 Audit 仍會因缺檔阻斷。正式驗收依據是檔案已還原，以及最終 Repository Audit 獨立通過。日常 Development 以 tracked diff 與明確 Module 路徑工作，不再展開這些目錄；若未來要永久刪除，必須先修改 Audit／Retention Contract，使 Evidence 不再是 blocking dependency。

## Fast Path 鐵律

1. 一個小型 Development Batch 最多兩個開發子任務，預設一個主要實作者。
2. 共享 Go Seam／Runtime 由 Terra 一次完成實作與目標測試。
3. Luna 不是固定必開；只做 write set 分離的 Oracle／Golden、有界模組或 Milestone Review。
4. 父 Thread 每批只做一次 fan-in；一般差異只退回原子任務一次。
5. 一次有界修正後仍失敗就停止並升級，不建立多輪 review → remediation → review 鏈。
6. 局部功能先累積 Development Receipt；完整驗證與治理只在 Milestone 執行一次。

## 營運邊界

本次只改變平台開發 Workflow；沒有修改 Model Routing、Go 交易 Runtime、Automation、Paper、Live、Risk、Broker 或任何投資權限。

## 驗證

- Fast Path 文字契約：7 項 assertions 通過。
- YAML parse、`git diff --check` 與 staged secret scan：通過。
- `report audit --cycle 2026-08-09`：2,752 checks、0 failures、143 個既有非阻塞 legacy gaps。
- Standards Review：Luna 原始發現兩項治理表述 blocker；父 Thread修正完成狀態與診斷證據分類後，只退回同一 Reviewer 做一次有界複核，結果 PASS、0 remaining findings。
- Spec Review：Terra PASS、0 blocking findings。
