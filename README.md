# AI Quant Lab

AI Quant Lab 是一個 **Agent-Driven Investment Workspace + Go Operational Runtime**。

它不是單一程式交易 Bot，也不是一個等待人類逐步操作的量化應用程式。Agent 負責研究、判斷、投資組合、治理與重大決策；Go Operational Runtime 負責長時間、狀態化、可恢復且可稽核的營運執行；CLI Tools 則提供受控、確定性的市場、策略、風控、券商、報告與營運能力。

```text
你：設定任務、政策與重大批准
              ↓
AI / Agent Control Plane
研究、判斷、Portfolio、治理、Workflow、Release 決策
              ↓
Go Operational Runtime
Cycle／Policy Lease／Manifest／Strategy Caller／Event Chain
Paper Runtime／Reconciliation／Alert／Linux Container
              ↓
Deterministic CLI Tools
market／strategy／backtest／portfolio／risk／broker／report／memory／ops
              ↓
FinMind／永豐 Shioaji／其他可替換能力

Operational QA 獨立驗證正式 Automation、Runtime、告警與 E2E，
不得被 Agent、Runtime 或 Tool 繞過。
```

核心責任邊界：

- **Agent 是決策與治理層**：處理需要推理、研究、判斷、Portfolio 決定、例外升級與人類批准的工作。
- **Go Operational Runtime 是營運執行層**：承接長時間與狀態化工作，管理 Cycle、Policy Lease、Runtime Manifest、事件鏈、Paper Runtime、Reconciliation、Alert 與 Linux Container 執行；Windows Service 僅在雲端正式切換前保留為候選回復路徑。
- **CLI Tools 是確定性能力層**：提供固定契約；Tool 不得自行取得 Agent 的投資判斷權。
- **Risk Tool 與 Broker Tool 保持硬性邊界**：Risk 拒絕不可被 Agent 或 Runtime 覆寫；Broker Tool 是唯一券商出口。
- **Operational QA 是獨立放行層**：離線驗證、Runtime QA、Canary、Paper 新風險與 Live 皆受 Release Gate 約束。

完整架構與責任分工見 `docs/architecture/overview.md`。

## 使用方式

你只需要告訴 Agent 任務與本次條件，例如：

- 「執行今天盤前流程，使用台指期、Paper 模式、最大一口。」
- 「研究三個趨勢策略，但不要進入交易階段。」
- 「盤中監控目前部位，超過本次風險條件就退出。」
- 「盤後檢討並列出需要我批准的事項。」

市場、模式、商品、策略、資金與風險條件都由任務與版本化 Context／Policy 決定，不寫死在環境設定中。

Agent 不等於常駐 Runtime。需要持續、狀態化與可恢復的營運工作時，由 Go Operational Runtime 依已批准的 Context、Policy、Manifest、Release 與 Tool 契約執行；Agent 負責產生或更新允許 Runtime 執行的決策與治理輸入。

## Workspace 結構

```text
rules/        不可違反的治理、安全、模型與成本規則
skills/       Agent 可觸發的工作 SOP
agents/       團隊角色、責任與權限
workflows/    研究、盤前、盤中、盤後、Paper、Live 與治理流程
cmd/          Go CLI／Runtime 入口
internal/     Go Runtime 與確定性核心實作（依目前程式結構為準）
tools/        每個 Tool 的 CLI 契約與能力登錄
workspace/    Context、交接、決策、Candidate、Evidence 與 Tool Gap
strategies/   Strategy Library
reports/      對 AI Hedge Fund Manager 的報告
docs/         架構與其他說明文件
```

> 實際 Go package 與可執行入口以 repository 當前程式碼、`go.mod` 與 `tools/REGISTRY.yaml` 為準；README 只描述穩定的責任邊界，不取代程式與 Release Evidence。

## 唯一環境變數

只使用三個秘密：

- `FINMIND_TOKEN`
- `SHIOAJI_API_KEY`
- `SHIOAJI_SECRET_KEY`

它們由啟動 Agent／CLI／Runtime 的程序環境提供。Repository 不建立或讀取 `.env`。

## 已完成的基礎

- Rules、Skills、Agents、Workflows 與 Workspace Artifact 已建立。
- `market`、`strategy`、`backtest`、`portfolio`、`risk`、`broker`、`report`、`memory`、`ops` CLI 已實作並接受自動測試。
- FinMind TX 歷史資料、Market Regime 證據、期貨到期日曆與期限結構已驗證。
- 永豐正式環境維持受治理的安全邊界；模擬／Paper 能力依 Context、Risk、Broker 與 Release Gate 控制。
- Strategy Library 已能執行研究、Backtest、Validation 與 Paper Readiness；未合格策略會被拒絕或維持現金。
- Go Runtime 已進入 Operational Runtime 演進路徑，包含離線 Trading Runtime、Policy Lease／Cycle、策略 Runtime Caller、Manifest 編排、Paper Runtime Candidate 事件鏈、AWS Linux Container 目標、切換前的 Windows Service 候選與原生告警能力；各能力是否可用於正式新風險仍以目前 Release、Operational QA 與 Evidence 為準。

Strategy Signal Runtime、Portfolio Proposal、Daily Agent Orchestration、Paper Broker 帳務能力、自主研究漏斗與時間安全的組織記憶能力均已建立。Operational QA Agent 負責在任何 Canary 前，以正式 Automation 同身分驗證 Runtime 寫入、Retry、Watchdog、獨立告警及日盤／夜盤／跨午夜 E2E；QA 未通過不得累積新的 Experimental Paper Canary 證據。Live Trading 預設關閉。

QA 角色、Skill、Test Plan 及機械式 CLI Gate 均已建立：Release 凍結、Canary 啟用、Cycle Readiness、Canary 彙整與 `operational_ready` 升級都會重新驗證同一 Release 的獨立 QA 證據。任何舊 Release 不得用新證據回填；必須依目前治理規則建立與驗證新的 Release Binding。

目前 Agent Automation、Go Operational Runtime 與 Release／QA 狀態可能獨立演進；不得因某一層存在或測試通過，就推定另一層已獲得 Paper 新風險或 Live 權限。

完整 Tool 能力與驗證狀態以 `tools/REGISTRY.yaml` 為準。CLI 缺少能力時，Agent 與 Runtime 都不得直接呼叫第三方 API 或以臨時程式繞過正式契約。
