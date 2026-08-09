# 決策變更控制鐵律

## 不可跳過規則

每一次人類或 Agent 做出架構、政策、Context、策略生命週期、風控、資金、商品、外部Tool契約、Workflow、Automation、通知或完成標準決定時，都必須重新執行決策影響掃描。

已批准Scope與Frozen Plan內的局部`implementation_detail`依`rules/platform-development-verification-stages.md`使用Development差異檢查，不為每個小步驟製造完整掃描Artifact；在Milestone Verification集中執行完整固定點。不得把外部契約、共享Seam、權限或營運狀態變更偽裝成局部實作。

## 重大架構先確認鐵律

市場、商品、日夜盤、跨Session、Paper／Live、資金、Agent自主權、排程、資料來源、
告警方式或完成標準的決定，必須先依`rules/architecture-and-operational-release-gates.md`
完成版本化 Scope 與基金經理人確認。Agent不得因使用者沒有主動提到夜盤、故障恢復、
費率或其他項目就自行排除，也不得在實作後才補問。

已確認 Operating Scope 的 required Session 必須依`rules/session-scope-integrity.md`建立
Session 覆蓋矩陣。Task Context 的 `sessions` 僅描述當次工作窗口；不得將單一日盤或夜盤
Context、可用資料或既有 CLI 解讀為平台範圍縮減。任何 Coverage、Qualification、Automation
或「完整」結論遺漏 required Session 時，必須 fail closed 並建立 Tool Gap。

## 實作選擇來源鐵律

語言、Runtime、資料庫、Framework、部署、Concurrency、資料格式、Module／Interface／Seam／Adapter
邊界與遷移策略也屬於需要治理的 implementation choice，不得因「只是實作」而跳過人類決定。
每個新架構或里程碑Plan都必須依`rules/human-decision-and-implementation-choice.md`建立選項清單、記錄來源，
並把沒有明確人類來源的項目標記為`pending_human_decision`；現有程式或歷史 Decision 只能證明 Fact 或既有契約，
不能授權沿用其內部實作。

投資營運相關實作在發佈前必須通過`report operational-preflight`。單元測試通過、
設定為ACTIVE或本機可執行都不能替代真實Runtime Ledger與Canary。

## 告警與時間序列鐵律

任何告警、異常、Incident、Email通知或排程狀態的分析、處理、升級與決策前，必須先依`workflows/governance/alert-triage.md`取得含時區的目前台北時間，並明確比較事件發生、觀測、接收、建立／寄送通知、排程預定與實際執行時間。

- 先後順序未驗證前，不得宣稱事件「已發生」、「正在發生」、「即將執行」或由此推定根因與交易影響。
- 今天稍後、下一交易日或下個交易時段的排程必須標記為`future_scheduled`，不得誤報為即時風險。
- 時間、時區或交易日映射無法驗證時，結論只能是`unknown`。可立即停止新風險、取消、停損、降低部位或啟用Kill Switch；不得以不明時間資訊增加風險、恢復交易或覆寫Risk Tool。
- 任何由告警導出的Decision、Handoff、Run或對人類的結論，都必須記錄`analysis_as_of`、比較過的時間欄位、交易日／Session映射及已驗證或未知的時間序列結論。

## 必掃範圍

至少逐項檢查：

1. `rules/` 與活動 Policy／Mandate。
2. `workspace/context/`、活動 Selector、版本化 Context及其 SHA-256 鏡像。
3. `agents/` 的角色、權限與交接。
4. `skills/` 的 SOP。
5. `workflows/` 的步驟、停止條件與批准邊界。
6. `strategies/` 的定義、狀態、Qualification、Protocol及生命週期。
7. `tools/*/CLI.md`、Tool實作、Registry與上下游契約。
8. `workspace/templates/`、Decision、Handoff、Run、Report與不可變Evidence。
9. Codex Automations、排程、Prompt內的路徑、版本及SHA-256。
10. 測試、Audit、通知、費率、保證金、Kill Switch與Live安全閘門。

例行 Market、Portfolio、Validation 或 Review 決定仍須依其營運Workflow記錄影響掃描。平台Development局部步驟只記錄Plan範圍差異、受影響測試與是否需要升級；Milestone再掃描本節全部範圍。

## 固定點流程

```text
提出或更新架構／里程碑／營運決定
→ 第一次影響掃描
→ 列出所有需同步項目
→ 完成同步或記錄阻塞
→ 重新計算雜湊、更新排程與測試
→ 第二次影響掃描
→ 未處理項目為零才算完整生效
```

任何第二次掃描發現的新影響，都必須再完成同步並重掃，直到固定點。

Development局部步驟不宣稱Decision已完整生效；它們累積到Milestone Verification後才進入上述固定點。

## 狀態規則

- `pending`：尚未批准。
- `approved_pending_propagation`：已批准，但影響掃描或同步尚未完成；不得依此擴大權限或開始新風險。
- `approved`：已批准，且影響掃描完成、未處理項目為零。
- `rejected`：不採用。
- `superseded`：已由新版決定取代，歷史紀錄不得覆寫。

Decision 的 `impact_scan_status` 只能是：

- `pending`
- `in_progress`
- `blocked`
- `completed`

只有 `status: approved` 且 `impact_scan_status: completed`、`unresolved_items: 0` 的 Decision 才視為完整生效。

## 緊急安全例外

停損、取消委託、降低部位、Kill Switch或停止新風險可以先執行，以免等待掃描擴大損失；但只能降低風險，不得增加風險。事後必須立即補做影響掃描，且在掃描完成前不得恢復交易或提高曝險。

## 不可變紀錄

- 不修改既有不可變 Decision、Protocol、Execution Event或Evidence來假裝同步。
- 需要改變時建立新版本、`supersedes`關係與新雜湊。
- 缺少可確定驗證的 CLI 時建立 Tool Gap；不得用人工文字宣稱已通過Tool Gate。
