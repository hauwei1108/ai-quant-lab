# 人類決定與實作選擇鐵律

## 目的

本鐵律禁止 Agent 把現況、慣例、可用工具、個人偏好或推測，冒充成使用者已批准的架構或技術決定。

本鐵律特別防止以下情形：使用者只討論目標，Agent 卻自行決定 Python／Go、資料庫、Runtime、框架、部署方式、模組邊界或遷移策略，之後再把該選擇當成既定前提。

本鐵律本身不選擇任何語言或技術；它只規定誰可以作選擇、需要留下什麼證據，以及沒有證據時必須如何停止。

## 不得混用的五種內容

- `fact`：由 Repository、CLI、設定、測試或可驗證紀錄直接證明的現況。例如「目前某個 Tool 由 Python 實作」。Fact 只能描述現況，不能證明該實作已獲人類批准。
- `existing_contract`：已確認且需維持的外部 CLI、JSON、Evidence、錯誤行為、權限或可稽核語意。維持契約不等於授權沿用原本的語言或內部實作。
- `recommendation`：Agent 對選項的利弊、成本、風險、遷移順序與建議。Recommendation 沒有決策權。
- `human_decision`：使用者或已授權的人類在明確範圍內選定選項，且能以訊息、Decision 或確認過的 versioned Scope 回溯。只有這一類內容可以固定新的架構方向。
- `implementation_detail`：在已確認語言、Runtime、契約與權限邊界內，對不影響上述內容的局部可逆實作安排。Agent 可以處理，但必須明確標記為 detail，不能升格成架構決定。

## 何者必須取得人類決定

只要選擇會固定、改變、增加遷移成本，或影響執行、測試、部署、成本、可靠性、安全性、可回復性或權限邊界，就必須列入 `implementation_choices` 並取得人類決定。至少包括：

- 程式語言、Runtime、編譯器、套件管理、Framework 與主要第三方依賴。
- 資料庫、檔案格式、訊息佇列、序列化協定、Cache、Concurrency／Process 模型與儲存策略。
- Module、Interface、Seam、Adapter 的邊界；尤其是會影響外部契約、替換性、測試面、部署或 Agent 權限的邊界。
- 部署環境、作業系統、容器、排程器、啟動方式、可觀測性與升級／回滾方式。
- 將既有系統翻譯、重寫、雙跑、分階段切換、破壞相容性或保留相容層的策略。
- 模型、資料供應商、Broker／外部服務的實作 Adapter，以及任何可能改變交易、Risk、Paper／Live 或 Release 行為的選擇。

若只是已確認範圍內的局部重構，且同時滿足「外部契約不變、權限不變、Runtime／成本／可靠性不變、可快速回復」，可以標記為 `implementation_detail`；仍須在工作摘要中寫明這個判定及證據。

## 絕對禁止的推定

1. 既有程式使用 Python，只能證明目前狀態是 Python；不得推定 Python 已被選定。
2. 既有 SQLite、某個 Framework、某個 Provider 或某種部署方式，只能證明歷史實作；不得推定未來必須沿用。
3. 使用者選擇 Go，只能決定使用者明示範圍內的語言方向；不得自動推定資料庫、Runtime、Framework、Module／Seam、部署方式、遷移策略或所有 Tool 都要同時改成 Go。
4. 「沿用現有實作比較快／安全／便宜」、「Repository 已經這樣做」或「這是業界慣例」都是 Recommendation 或 Fact，不是人類決定。
5. 已確認的外部契約、Architecture Scope 或歷史 Decision，不得被解讀為未明示的內部技術授權。

## 開工前強制閘門

任何可能固定方向的設計、程式碼、設定、Tool、Workflow 或 Automation 工作開始前，Agent 必須完成以下順序：

1. 列出完整 `implementation_choices` 清單，至少包含目前狀態、候選方案、建議方案、影響範圍、可逆性與權限／營運影響。
2. 為每一項標記且只可使用以下狀態：`human_confirmed`、`existing_contract_only`、`implementation_detail`、`pending_human_decision`。
3. 對 `human_confirmed` 記錄明確決策來源；對 `existing_contract_only` 說明它只保護哪個契約；對 `implementation_detail` 說明為何不會固定架構；其餘一律列為待人類決定。
4. 向使用者提出每個待決選項的候選方案、取捨、風險、成本、遷移影響與「不決定」的後果。不得只報告 Agent 偏好的方案。
5. 建立或更新 Decision 與 versioned Architecture Scope，完成第一次 Decision Impact Scan。`confirmation_status: confirmed`、`pending_human_decisions: []`、implementation choice inventory 完整且沒有未授權推定前，不得開始會固定方向的實作。

## 人類決定的最低證據

每個 `human_confirmed` 選項至少要留下：

- `decision_id`、`decision_source`、`decided_at`（含 `Asia/Taipei` 時區）。
- 使用者選定的精確選項與適用範圍。
- 已考慮的替代方案、明確不包含的範圍，以及對契約、Runtime、成本、權限、Rollback 與 Release 的影響。
- 若是變更，與前一版 Scope／Decision 的 `supersedes` 關係；歷史紀錄不得覆寫。

「使用者沒有反對」、「先照現有做」、「這只是實作細節」不能作為 `decision_source`。

## 發現違規時的處置

若 Agent 發現自己已經在沒有決策來源的情況下固定了語言、Runtime、資料庫、架構邊界或其他 implementation choice：

1. 立即停止受影響的方向固定工作；不得繼續擴大變更，也不得用事後補問掩蓋原先的未授權選擇。
2. 將該選擇標記為 `unauthorized_inference`，建立修正 Decision／Tool Gap，並保留原始 Decision、Evidence 與 Git 歷史。
3. 不得修改不可變歷史來製造「事前已批准」的假象；必要時建立新版本並以 `supersedes` 取代。
4. 受影響的 Release、Canary、Paper 或 Live 入口維持 `blocked`／`approved_pending_propagation`，直到人類決定、Impact Scan、測試與適用的 Release Gate 完成。
5. 對使用者回報四件事：已證實的 Fact、Agent 原先的 Recommendation／推定、真正缺少的人類決定、目前停止的範圍。不得把推定說成使用者責任或既定政策。

安全性停止、取消委託、停損、降低部位與 Kill Switch 仍可先執行；這些安全動作不得被用來替代架構決定，也不得藉此增加權限或新風險。

## 實作前固定回報格式

平台開發或架構調整開始前，回報必須明確分成：

```text
Fact：已由 Repository／Scope／CLI 證明的現況
Existing contract：需要維持的外部行為
Recommendation：Agent 建議的方案與取捨
Human decision required：仍需使用者選擇的項目
Confirmed scope：本次已獲授權的範圍
Not inferred：Agent 不會從現況或沉默推定的項目
```

任何一項 `Human decision required` 尚未完成時，Agent 可以做比較、原型、契約設計與不固定方向的分析，但不得把未決方案寫入正式 Runtime、Scope、Automation、Paper／Live 或 Release。
