# AI Quant Lab

AI Quant Lab 是一套 **以 AI 輔助研究的個人量化交易系統 + 本機 Operational Runtime**。目標是可信的研究結果、可靠的執行與合理的個人維護成本；AI 的自主程度和角色數量不作為成果指標。

目前使用已建立的資料、回測、策略與 Paper 主機（AWS 台北的專用 EC2，2026-10-27 決定）。短期主線是修復日常 Paper 的執行與恢復、如實呈現完成範圍、集中驗證少量既有研究線索。固定策略的盤前權限沿用既有契約；本次開發將盤中 AI 建議改為觀察比較，原定退出與安全檢查由 Runtime 執行。正式部署狀態需由 Owner 在 Paper 主機以 `aiql-agent-paper status` 查核，不能從本文件推定新版本已上線。

```text
AI Research Agent
研究假說／Backtest／淘汰候選
              ↓
Strategy Qualification
凍結資料、參數、成本與樣本切分，在 Development 環境正式驗證
              ↓
1-Day Fixed Experimental Paper
確認策略能安全、正確地接入正式 Runtime
              ↓
Strategy Pool
通過單日完整 Paper 驗收的策略自動進入可選名單
              ↓
Market Regime Agent
每個交易日以當時已知資料判斷市場狀態
              ↓
Portfolio Agent
從合格策略池最多選一個符合 Regime 的策略，也可以選 Cash
              ↓
本機 Operational Runtime
Decision Validation → Risk Gate → Broker → Position → EOD Flatten → Reconcile
              ↓
SQLite Evidence
保存 Decision／Risk／Order／Fill／Reconciliation 等可追查紀錄
              ↓
Daily AI Review（演進方向）
利用營運 Evidence 檢討策略、Regime、Execution 與新的 Research 線索
```

這套系統的目標不是讓 LLM 直接自由下單，而是讓 AI 專注在最有價值的研究、推理、市場理解與 Portfolio 選擇；所有交易副作用都必須通過確定性的 Runtime、Risk 與 Broker 邊界。

核心責任邊界：

- **Research / Market / Portfolio Agent 是 AI 投資決策層**：研究新策略、判斷 Market Regime、比較已驗證策略並決定當日使用策略或 Cash。
- **Strategy Qualification 是策略放行層**：本機研究可以快速探索，但準備進入正式 Strategy Library 或 Experimental Paper 的候選，必須以凍結資料契約、參數、成本與樣本切分在 Paper 主機的 Development 環境重跑。
- **Experimental Paper 是 Runtime 整合驗收層**：策略至少單獨完成一個完整交易日，驗證進場、風控、退出、收盤零部位與可追查紀錄；目的不是以多日 Paper 再次證明策略一定獲利。
- **本機 Operational Runtime 是營運執行層**：承接長時間、狀態化與可恢復的 Paper 工作，管理 Decision Validation、Risk、Broker、Position、EOD Safety、Reconciliation、Alert 與 SQLite Evidence。
- **Risk Tool 與 Broker Tool 是硬性安全邊界**：Risk 拒絕不可被 Agent 或 Runtime 覆寫；Broker Tool 是唯一券商出口；狀態不明時先 Status + Reconcile，不得盲目重送。
- **Live Trading 預設關閉**：Experimental Paper、Strategy Pool 或 AI Portfolio 選擇都不等於 Live 授權。

完整架構與責任分工見 `docs/architecture/overview.md`。

## 使用方式

你只需要告訴 Agent 任務與本次條件，例如：

- 「研究三個與現有策略機制不同的 TMF 策略，但不要進入交易階段。」
- 「將已通過 Qualification 的候補策略完成一次 Fixed Experimental Paper 驗收。」
- 「執行今天盤前流程，依 Market Regime 從已通過 Paper 的策略池選一個策略或 Cash。」
- 「盤中只能維持既有策略或降低風險，不得切換到另一個策略。」

市場、模式、商品、策略、資金與風險條件都由任務與版本化 Context／Policy 決定，不寫死在環境設定中。

Agent 不等於常駐 Runtime。需要持續、狀態化與可恢復的營運工作時，由本機 Operational Runtime 依已批准的 Context、Policy、Strategy、Release 與 Tool 契約執行；Agent 負責產生允許 Runtime 驗證與執行的投資決策。

## Workspace 結構

```text
CLAUDE.md     互動式開發 Agent（Claude Code）每次載入的最小工作規則
.claude/      開發 Agent 的 skills、子 Agent、path-scoped rules 與 hooks（不進 Runtime 映像）
rules/        Runtime 與 CLI 讀取的政策資料，以及安全、決策與策略生命週期規則
cmd/          Go CLI／Runtime 入口
internal/     Go Runtime 與確定性核心實作（依目前程式結構為準）
tools/        每個 Tool 的 CLI 契約與能力登錄
workspace/    Context、決策、Candidate、研究週期與必要工作 Artifact
strategies/   Strategy Library 與 Strategy lifecycle
reports/      本機產生的報告輸出（`reports/**` 不提交，Repository 只留 `.gitkeep`）
docs/         架構與其他說明文件
```

> 實際 Go package 與可執行入口以 repository 當前程式碼、`go.mod` 與 `tools/REGISTRY.yaml` 為準；README 只描述穩定的責任邊界，不取代程式、活動 Context、Runtime Evidence 或 Release 狀態。

## 秘密與環境

目前使用的主要秘密包括：

- `FINMIND_TOKEN`
- `SHIOAJI_API_KEY`
- `SHIOAJI_SECRET_KEY`

秘密由正式執行環境提供。Repository 不建立、讀取或提交 `.env`，也不把 Runtime 秘密、帳戶資料或營運 SQLite 複製進 Git。

## 目前已建立的能力

- Runtime 政策（`rules/`）、Context 與 Strategy lifecycle 已建立；開發 Agent 的工作規則集中在 `CLAUDE.md` 與 `.claude/`。
- AI Research 能持續提出、Backtest 與淘汰策略候選，失敗研究同樣保留為避免重複探索的 Evidence。
- Strategy Qualification 與 Experimental Paper Fast Path 已建立；固定策略可在守住既有商品、Session、Risk、Broker 與 Live 邊界下快速進入真實交易日驗收。
- 通過至少一個完整 Experimental Paper 交易日的策略，可進入受限 Paper Strategy Pool；Portfolio Agent 每日最多選一個符合 Regime 的策略，也可以選 Cash，盤中不得換策略。
- Operational Runtime 已承接 Paper operating day、Decision Validation、Risk、Broker、Position、EOD Safety、Reconciliation、Recovery 與 SQLite Evidence。
- Paper 在 AWS 台北（ap-east-2）的專用 EC2 Linux 主機（arm64；流程也支援 amd64）運行：Owner 以本機建置的 exact image ID 與 Go 控制面 `aiql-agent-paper` 安裝、發布與回復（`docs/operations/paper-host.md`）；GitHub Actions 只做驗證。
- Live Trading 預設關閉；任何 Paper 成果都不自動授予 Live 權限。

下一階段依序改善 Paper 可靠性、研究處置與試驗歷史、以及 AI 的增量效果比較。多策略動態配置、多日聯合避險、更多 Agent 與大型模型平台延後；上方策略池流程描述既有演進方向，並非目前日常 Paper 已具備的完整運作成果。工作範圍見 `workspace/decisions/2026-09-07-personal-quant-reliability-and-research.md`。

完整 Tool 能力與驗證狀態以 `tools/REGISTRY.yaml` 為準。CLI 缺少能力時，Agent 與 Runtime 都不得直接呼叫第三方 API 或以臨時程式繞過正式契約。
