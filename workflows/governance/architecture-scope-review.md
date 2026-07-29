# 重大架構範圍確認 Workflow

## 觸發條件

新增或改變市場、商品、Session、持倉期間、Paper／Live、資金、Agent自主權、
策略生命週期、排程、模型、成本、通知、資料來源、Broker或完成標準。

## 步驟

1. 讀取`rules/architecture-and-operational-release-gates.md`。
2. 以`workspace/templates/architecture-scope.yaml`建立版本化 Scope Artifact。
3. 逐項填寫市場／商品、Session、模式、風險、Agent權限、策略、資料、Execution、
   Automation、告警、成本與驗收標準；未知不得留白，必須標記`pending_human_decision`。
4. 對每個待決項目向基金經理人提供建議、好處、代價及不決定的影響。
5. 人類明確決定後建立 Decision，執行第一次 Decision Impact Scan。
6. 只有 Scope `confirmation_status: confirmed`且待決項目為零，才可開始會固定方向的實作。
7. Scope 改變時建立新版本與`supersedes`，不得覆寫歷史。
8. Scope 確認後，每個後續 Task 仍必須依`workflows/governance/session-coverage-gate.md`處理所有 required
   Session；不得以單一日盤或夜盤 Context 重新縮減已確認範圍。

## 緊急例外

停止新風險、取消、停損、降低部位或 Kill Switch不等待 Scope確認；不得藉緊急例外
建立新市場、新Session、新策略或提高權限。
