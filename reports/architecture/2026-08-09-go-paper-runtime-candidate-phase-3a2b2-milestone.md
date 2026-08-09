# Go Paper Runtime Candidate Phase 3a2b2 里程碑報告

## 結論

Phase 3a2b2 的全 Go TMF Paper 交易生命週期候選已完成。正式訊號後續可經 typed Risk Policy 1.3、TMF Paper Broker lifecycle、不可變 audit chain 與既有 SQLite runtime event／outbox seam 運作，不依賴 Python、外部程序、真實券商或 SQL migration。

本里程碑只完成離線候選建置與驗證。`operational_ready` 固定為 `false`；Windows Service 維持 `Manual / Stopped`，沒有啟用 Paper Canary、Live、Automation 或任何新風險。

## 已完成範圍

### Risk Policy 1.3

- 建立 typed TMF Paper proposal、broker snapshot、order 與 overnight stress 契約。
- 固定 20 萬元資本、一口上限、每筆 4,000 元計畫損失、日損與 drawdown 分級、40% 保證金利用率、每次來回 80 元成本。
- Snapshot 必須由 Broker 產生、已驗證、非 fixture，且 `AsOf` 在評估時間 15 分鐘內。
- 夜盤開倉必須明確標記為隔夜部位，並附上同一 Task、商品、策略與版本的通過壓力測試；不得用 `OvernightPosition=false` 繞過。
- Risk 拒絕不可由 Broker 覆寫；Close 只在既有曝險存在時作為降低風險動作。

### TMF Paper Broker 生命週期

- 支援一口 TMF 日／夜盤 LMT ROD submit、touch fill、untouched expire 與冪等 replay。
- 支援夜盤跨午夜交易日映射，跨午夜仍屬前一交易日的 night Broker Policy session。
- 支援保護停損的保守跳空成交模型，以及日盤收盤、夜盤 04:45–05:00 的 force-flat。
- 夜盤 04:55 新鮮即時 quote 可作 force-flat；這是只降低曝險的明確安全例外，不要求 quote 已 completed，但仍驗證 Session、時間與同一 stop-monitor evidence。
- Broker Snapshot 保存真實 `AsOf` 並由時間差推導 `Current`；不接受呼叫端自行宣稱 current。
- 日／夜 Task 共用帳戶聚合會自行驗證 Snapshot 時效、相同交易日、一口總曝險、保證金與 high-water／drawdown。

### Audit、Replay 與 Readiness

- TMF submit、fill、expire、stop check、stop fill、force-flat、snapshot 形成不可變 hash chain。
- Journal 經既有 `runtime_events` 與 `artifact_outbox` seam 持久化，未新增 schema 或 migration。
- Journal 失敗會進入 governance-pending 並 fail closed。
- 日盤、夜盤與跨午夜 coverage 在未取得獨立 Operational QA 前，不會自動提升為 ready。

## 審查結果

Standards 與 Spec 兩軸審查已完成，並封閉下列發現：

- 平台階段修正為 `operational_release`，避免把具營運可能性的候選誤標為 development。
- TMF ledger state 收斂為獨立私有狀態；`ObservedAt` 與 `EventAt` 語意分離。
- Risk proposal 補齊 Task、Mode、Product、Strategy、Version、Status 與 broker snapshot 身分。
- 成本固定為 80 元，不接受零成本或呼叫端任意成本。
- 共用帳戶補齊一口總上限、40% 保證金、high-water 與 drawdown。
- Snapshot 時效改由可信時間欄位計算；夜盤開倉不得繞過 overnight stress。

審查曾建議夜盤 force-flat 只能使用 completed summary。此項未採用，因 Policy 需要 04:55 新鮮 quote 在 05:00 前降低曝險；目前實作將其限制為同 Session、同 evidence、已先完成 stop-monitor 的風險降低例外。

## 驗證證據

- `CGO_ENABLED=0 go test -count=1 ./...`：通過。
- `go vet ./...`：通過。
- `report audit --cycle 2026-08-09`：`run_id=eefe6c925bf14ca88ff22b99dd43b267`，2752 checks，0 failures。
- Audit artifact：`reports/audit/2026-08-09/audit-07dbe8ed94cc.json`，SHA-256 `d3884325510cc229598d624c6ff020532164f313ba4c5be714dc05c334f8d253`。
- 143 筆既有 legacy gaps 均為已分類的 historical non-blocking gaps，未被修改或刪除。
- `001_initial.sql` SHA-256：`3821ecbce0dafcb2590b4d69d23649d349968f702e95a09fa000201d09164910`。
- `002_operational_qa_gate.sql` SHA-256：`c0f72137895c72e00016ecd08e2dd3f68d35a5144af85b7d0906d1065a5610a2`。
- Windows Service `AIQuantLabRuntime`：`Manual / Stopped`。

## 尚未完成的營運閘門

- Phase 3b：Windows Service SCM、交易日曆與部署契約；完成後仍維持 `Manual / Stopped`。
- Phase 3c：版本化 Operational Preflight、獨立 Operational QA、正式同身分 day／night／cross-midnight／fault smoke 與 Paper Canary。
- Live 維持關閉；本里程碑不提供 Live 資格或策略有效性結論。
