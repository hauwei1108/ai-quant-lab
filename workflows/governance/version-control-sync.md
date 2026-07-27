# 版本控制同步 Workflow

## 觸發條件

每個會讀寫Repository的使用者任務、Agent工作、Automation或治理同步，在回報完成前執行。

## 步驟

1. 執行`git status --short --branch`，辨識本次任務、使用者既有及並行流程的變更。
2. 若沒有實質變更，記錄`no_changes`並停止；不得建立空commit。
3. 若有未分類或未授權變更，停止提交並向使用者回報，不得混入或丟棄。
4. 執行相關測試、YAML／JSON驗證、機密掃描；治理、Tool、Context、Policy或Automation變更另執行`report audit`與決策影響固定點重掃。
5. 只stage已確認範圍，檢查staged diff、機密、大型檔案與`.gitignore`邊界。
6. 使用繁體中文或專案一致語言建立能說明完整變更的commit。
7. Push當前分支至已設定的Git遠端，不得使用force push繞過衝突或保護規則。
8. 驗證：
   - `git status --short --branch`沒有本次任務遺留變更。
   - `git rev-parse HEAD`等於遠端追蹤分支。
   - `git ls-remote`的分支SHA等於本機`HEAD`。
9. 回報Repository、分支、commit SHA、驗證結果及任何未同步變更。

## 停止條件

- 測試、機密掃描、Audit或決策影響重掃失敗。
- 變更範圍無法歸屬或尚未取得必要授權。
- Git remote、驗證、權限、網路或分支保護阻止push。
- Push後本機與遠端SHA不一致。

停止時保留可恢復狀態，標示`pending_commit`或`pending_push`，不得宣稱任務完成。
