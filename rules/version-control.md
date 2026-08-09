# 版本控制同步規則

## 強制原則

Repository內只要存在本次任務產生的實質變更，Agent在宣稱任務完成前必須：

1. 確認變更範圍只包含本次任務及使用者明確授權的內容。
2. 執行與風險相稱的測試、格式驗證、機密掃描及必要Audit。
3. 建立語意清楚的Git commit。
4. 將commit push至已設定的遠端當前分支。
5. 驗證本機`HEAD`、遠端追蹤分支及`git ls-remote`結果一致。

`commit`與`push`是任務完成條件，不是可選的Session收尾動作。

依`rules/platform-development-verification-stages.md`執行的同一開發批次，可由多個Development子任務先回傳輕量Receipt，再由父Thread於Milestone Verification統一驗證、commit與push。子任務Receipt不宣稱使用者任務完成，也不必各自製造中間commit；父Thread在結束本次使用者任務或里程碑時仍須完成本規則全部步驟。

## 提交邊界

- 以完整、可驗證的任務結果為提交單位，不提交已知失敗或尚未完成的中間狀態。
- 不建立空commit。
- 不得擅自混入其他使用者、Agent或Automation的並行變更；先辨識來源及範圍，僅在使用者已明確授權整個工作樹時才可共同提交。
- 不得為了得到乾淨工作樹而刪除、覆寫、reset或丟棄不屬於本次任務的變更。
- 不得將`.env`、秘密、憑證、個人帳號、被`.gitignore`排除的機密或執行資料加入Git。

## 失敗關閉

遇到下列任一情況，不得宣稱任務已完整完成：

- 必要測試、格式驗證、機密掃描或Audit失敗。
- 尚有未分類或未授權的工作樹變更。
- 遠端不存在、驗證失敗、權限不足、網路中斷、push被拒絕或本機與遠端SHA不一致。

測試通過但push失敗時，可以保留本機commit，但必須回報commit SHA、失敗原因及`pending_push`狀態；不得重寫歷史或繞過分支保護。

## 安全與權限

- 本規則只授權版本控制同步，不擴大投資、Risk、Broker、Live、通知或外部協作權限。
- Risk Tool拒絕、Kill Switch、停止新風險、取消委託及降低部位不因Git同步而延遲；緊急安全動作完成後再補做commit與push。
- 受保護分支、Review或PR要求由Repository設定決定，本規則不得繞過。
