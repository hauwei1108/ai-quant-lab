# 版本控制同步規則

## 需要同步的變更

下列變更在一個可驗證批次或里程碑完成時 commit 並 push：

- Source code、測試與外部 CLI Contract。
- 活動 Rule、Policy、Context 或 Strategy Version。
- Release、正式 Automation Definition 或部署設定。
- 使用者明確要求保存的正式文件。

研究中間稿、例行報告、Runtime observation、Alert、Cost observation及其他自動產生 Evidence，不因單一檔案建立而各自觸發 commit／push；若 Repository 仍保存它們，應在相關營運批次集中處理。

## 同步要求

1. 只包含本次任務及使用者明確授權的變更。
2. 執行與風險相稱的測試、格式與秘密檢查。
3. 檢查 staged diff 後建立語意清楚的 commit。
4. Push 當前分支並確認本機與遠端 SHA 一致。

不得混入、刪除、覆寫、reset 或丟棄其他使用者、Agent 或 Automation 的並行變更。Push 失敗時保留本機 commit並回報 `pending_push`；不得 force push。

取消、停損、Risk Exit、降低部位、強制歸零、Kill Switch與Reconciliation永遠不等待Git同步。
