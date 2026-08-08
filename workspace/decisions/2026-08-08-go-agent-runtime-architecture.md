---
decision_schema_version: 1
decision_id: go-agent-runtime-architecture-20260808
created_at: 2026-08-08T15:48:44+08:00
owner: AI Hedge Fund Manager
status: approved
decision_type: platform_architecture_and_runtime_migration
impact_scan_status: completed
unresolved_items: 0
decision_source: 本次架構分析對話及使用者最終回覆「批准這四項」
exact_human_choices:
  - 所有第一方可執行程式轉為Go
  - Go 1.26最新安全修補版，目前固定1.26.5
  - SQLite使用純Go Driver且不依賴CGO
  - 單一常駐Windows Service與有界工作併發，不拆微服務
  - Go標準函式庫加官方OpenAI Go SDK，不引入額外應用或Agent Framework
  - Sol負責主Thread規劃，Terra負責整合與高風險實作，Luna負責契約固定的有界模組
authority_effect: none_until_separate_operational_release
investment_decision: false
risk_approval: false
execution_authorization: false
paper_expansion_permitted: false
live_effect: none
---

# Go、投資 Agent 與確定性 Runtime 架構

## Fact

- Repository目前以36個Python檔、9個CMD wrapper與2個SQL migration為主要第一方執行面，尚無Go程式。
- Windows Host目前找不到`go`命令，Go Toolchain尚未安裝或未在PATH。
- 現行外部CLI、JSON envelope、exit/error、Evidence語意、SHA-256、immutable lifecycle及fail-closed行為已由`architecture-convergence-preserve-contracts-20260803`固定為遷移 seam。
- 現行Operating Scope仍是TMF Paper 1.5.0；Live關閉，required Session為day、night及cross_midnight。
- 投資營運的活動Model Routing Policy 1.4.0只有Sol與Terra；Luna改由本Decision批准的versioned Plan-bound Policy註冊，避免切換全域Selector破壞既有不可變QA Plan。

## Existing Contract

Go遷移必須保留現行CLI invocation、JSON envelope、exit/error behavior、Evidence schema meaning、SHA-256 binding、immutable lifecycle及fail-closed semantics。Risk Tool拒絕不可覆寫，Broker Tool仍是唯一券商出口；歷史Evidence不得改寫或因遷移被清除。

## Recommendation

採Investment Policy Lease與Strategy Ensemble：Investment Agent每Session或重大事件提出有版本、風險上限、失效條件與TTL的配置租約；Go Deterministic Runtime依租約完成訊號、Portfolio Target、Risk、Execution、Schedule、Reconcile與Evidence。固定工作不由Codex Automation進行高頻輪詢。

遷移採expand–migrate–contract：先建立Go contract baseline與Foundation，後續逐Module shadow parity、切換Caller、重新建立Runtime fingerprint與Paper Evidence，最後才依Artifact分類刪除確認無用的Python或資料檔。

## Human Decision

使用者已明確批准：

1. 所有第一方可執行程式以Go為目標，不新增Python。
2. Toolchain固定為Go 1.26.5；未來patch升級建立新的Release fingerprint。
3. 保留SQLite，Go端採純Go Driver且禁止CGO。
4. 部署為單一常駐Windows Service，以有界工作併發，不拆微服務。
5. 使用Go標準函式庫與官方OpenAI Go SDK，不使用額外應用或Agent Framework。
6. Sol/high只負責規劃與Freeze；Terra/high執行共享Seam、Runtime、部署、Broker、Risk及切換；Luna/medium執行契約固定、路徑有界的模組。
7. Production Investment Agent只輸出Policy Lease，不直接繞過Risk或Broker逐筆交易。
8. 實盤仍維持關閉；本Decision不啟用Automation、Paper新風險或Live。

## Module／Interface／Seam／Adapter

- `Policy Lease Module`：Interface為版本化租約Schema、TTL、允許策略與權重、風險預算、禁交易及失效條件；Implementation可使用OpenAI Responses Adapter。
- `Deterministic Runtime Module`：Interface為固定排程、租約載入、訊號計算、目標部位、風控、執行、對帳與Evidence終態；Implementation為單一Go Windows Service。
- `CLI Contract Module`：Interface就是既有command、JSON、exit/error與副作用語意；Go Adapter必須通過characterization baseline。
- `Evidence Module`：Interface為canonical serialization、SHA-256、append-only及immutable export；Domain Module不得自行重做。
- `Market/Broker Adapter Seam`：Go透過Shioaji HTTP/SSE本地Server使用可替換Adapter；Broker仍是唯一下單出口。
- `Storage Adapter Seam`：SQLite語意、Migration、WAL、foreign key、transactional outbox及event rebuild契約保留；純Go Driver的具體套件須在DB Module Plan固定後才可加入。

## 遷移與回滾

- Phase 0只建立Go Toolchain、Module、Contract characterization與共用Foundation，不修改DB、Automation、Paper、Live、Risk或Broker。
- 後續每個Module使用獨立Frozen Plan及Execution Envelope；共享路徑不得平行修改。
- Go與Python shadow結果不一致時維持Python operational baseline與Paper新風險Freeze，不得直接切換。
- Python刪除前先完成Reference／Dependency Scan及Artifact Classification；Active保留、Historical Evidence保存、Deprecated封存、Unknown隔離，只有Disposable可刪除。

## Session及Release影響

required Session仍為day、night及cross_midnight。Phase 0沒有投資或營運結論，三者均以`explicitly_not_applicable_with_route`指向後續Runtime parity與Operational QA；不得因此縮減平台Session。

任何Go變更進入Automation或Paper前，必須建立新Release fingerprint、Operational Preflight、獨立Operational QA、正式Runtime Smoke、故障告警及日夜盤／跨午夜E2E。Live另需人類批准。

## 影響掃描

- 初次掃描：`workspace/decision-impact-scans/go-agent-runtime-architecture-20260808-initial.yaml`
- 同步後重掃：`workspace/decision-impact-scans/go-agent-runtime-architecture-20260808-rescan.yaml`
- Architecture Scope：`workspace/governance/operating-scope/ai-quant-lab-go-agent-runtime-1.0.0.yaml`
- Platform Plan：`workspace/plans/go-agent-runtime-migration-1.0.0.yaml`

同步期間第一次Audit因全域Cost Policy Selector切換造成既有不可變QA Plan雜湊漂移而失敗；架構隨即修正為Plan-bound Model／Cost Policy，恢復投資營運活動Selector後再次Audit通過（2,752 checks、0 blocking failure）。這個修正保留在不可變Audit紀錄，不以覆寫歷史方式隱藏。

Decision Impact Rescan為零未處理項目後，本Decision轉為`approved`。Phase 0子Thread仍不得取得任何投資或營運權限；Git同步是開始子Thread前的額外執行Gate。
