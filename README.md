# AI Quant Lab

AI Quant Lab 是一個 **Agent-Driven Investment Workspace**。

它不是程式交易系統，也不是一個等待人類操作的量化應用程式。Agent 是研究、判斷、投資組合與執行工作的主體；CLI 只是 Agent 使用的固定 Tool。

```text
你：設定任務、政策與重大批准
              ↓
AI 投資團隊：依 Rules、Skills、Agents、Workflows 工作
              ↓
Operational QA：獨立驗證正式Automation、Runtime、告警及E2E
              ↓
CLI Tools：market／strategy／backtest／portfolio／risk／broker／report／memory／ops
              ↓
FinMind／永豐 Shioaji／其他可替換能力
```

## 使用方式

你只需要告訴 Agent 任務與本次條件，例如：

- 「執行今天盤前流程，使用台指期、Paper 模式、最大一口。」
- 「研究三個趨勢策略，但不要進入交易階段。」
- 「盤中監控目前部位，超過本次風險條件就退出。」
- 「盤後檢討並列出需要我批准的事項。」

市場、模式、商品、策略、資金與風險條件都由任務決定，不寫死在環境設定中。

## Workspace 結構

```text
rules/        不可違反的治理與安全規則
skills/       Agent 可觸發的工作 SOP
agents/       團隊角色、責任與權限
tools/        每個 Tool 的 CLI 契約
workflows/    盤前、盤中、盤後與研究交接流程
workspace/    任務 Context、交接、決策、Candidate 與 Tool Gap
strategies/   Strategy Library
reports/      對 AI Hedge Fund Manager 的報告
```

## 唯一環境變數

只使用三個秘密：

- `FINMIND_TOKEN`
- `SHIOAJI_API_KEY`
- `SHIOAJI_SECRET_KEY`

它們由啟動 Agent／CLI 的程序環境提供。Repository 不建立或讀取 `.env`。

## 已完成的基礎

- Rules、Skills、Agents、Workflows 與 Workspace Artifact 已建立。
- `market`、`strategy`、`backtest`、`portfolio`、`risk`、`broker`、`report`、`memory`、`ops` CLI 已實作並接受自動測試。
- FinMind TX 歷史資料、Market Regime 證據、期貨到期日曆與期限結構已驗證。
- 永豐正式環境維持唯讀與 Kill Switch；模擬環境已完成 Risk 授權、送單、查詢、撤單及外部對帳閉環。
- Strategy Library 已能執行研究、Backtest、Validation 與 Paper Readiness；未合格策略會被拒絕或維持現金。

Strategy Signal Runtime、Portfolio Proposal、Daily Agent Orchestration、Paper Broker 帳務能力、自主研究漏斗與時間安全的組織記憶能力均已建立。Operational QA Agent負責在任何Canary前，以正式Automation同身分驗證Runtime寫入、Retry、Watchdog、獨立告警及日盤／夜盤／跨午夜E2E；QA未通過不得累積新的Experimental Paper Canary證據。Live Trading預設關閉。

QA角色、Skill、Test Plan及機械式CLI Gate均已建立：Release凍結、Canary啟用、Cycle Readiness、
Canary彙整與`operational_ready`升級都會重新驗證同一Release的獨立QA證據。既有RC4不得回填；
必須建立綁定事前Plan的新Release，並由未參與建置的QA執行身分正式驗收後才可進Canary。

目前已啟用三類安全 Agent 排程：每日研究投資團隊、兩個凍結策略前瞻 Shadow Observation，以及受 Trial Governance 約束的夜間自主策略研究。它們都不能自行升級至 Paper 或 Live。

完整能力與驗證狀態以 `tools/REGISTRY.yaml` 為準。CLI 缺少能力時，Agent 仍必須建立 Tool Gap，不得直接呼叫第三方 API 或臨時繞過。
