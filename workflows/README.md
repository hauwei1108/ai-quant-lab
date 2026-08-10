# Workflows

Workflow 定義 AI Quant Lab 的工作與治理順序，但 **Workflow 不等於 Runtime**。

總控 Skill 依使用者意圖、Context、Policy 與目前狀態選擇 Workflow。需要研究、判斷、治理或人類批准的工作由 Agent 依 Workflow 執行；需要長時間、狀態化、可恢復的營運執行時，由 Go Operational Runtime 依已批准的 Context、Policy、Manifest、Release 與 Tool 契約承接。

```text
Agent Workflow
研究／判斷／Portfolio／治理／批准
        │
        ▼
版本化 Context／Policy／Decision／Manifest
        │
        ▼
Go Operational Runtime
Cycle／Lease／State／Event Chain／Paper Runtime／Reconciliation／Alert
        │
        ▼
Deterministic CLI Tools
market／strategy／backtest／portfolio／risk／broker／report／memory／ops
```

Agent、Go Runtime 與 CLI Tool 的責任不得混用：

- Agent 不應被描述成必須常駐輪詢市場的 Runtime。
- Go Runtime 不取得研究、Portfolio、風控覆寫或策略升級等 Agent 決策權。
- CLI Tool 提供固定契約，不因被 Runtime 呼叫而取得投資決策權。
- Risk Tool 拒絕不可被 Agent 或 Runtime 覆寫；Broker Tool 仍是唯一券商出口。
- Operational QA 與 Release Gate 同時約束 Agent Automation 與 Go Runtime 的正式營運能力。

任何步驟缺少必要正式能力時，必須標記 Tool Gap 或依治理規則 fail closed；不得用臨時程式、直接第三方 API 或未批准 Runtime 路徑取代正式 Tool。

完整分層見 `docs/architecture/overview.md`。

## 組織記憶 Workflow

- `memory/daily-memory-cycle.md`：在決策前依知識截止時間召回可驗證歷史，在完整週期後提出不具投資權的教訓候選。

## 平台開發 Workflow

- `platform/plan-to-execution-model-separation.md`：由 Sol 規劃與 Freeze；Development 以目標測試與輕量 Receipt 平行執行，Milestone 集中做完整 fan-in／Audit／Review，Operational Release 才執行營運 QA；未註冊的 Model alias 不得被 Thread 名稱默認啟用。

Go Runtime 的程式實作、Service 化或 Runtime caller 切換屬平台能力變更；只有通過相應 Milestone／Operational Release Gate 後，才可把離線或 Candidate 能力視為正式營運能力。

## 研究 Workflow

- `research/strategy-pipeline.md`：Idea 到正式驗證的研究生命週期。
- `research/shadow-observation.md`：凍結策略後以 Engine Fingerprint 與每週批次累積長期前瞻研究證據；不送單、不改寫既有 Validation，也不阻擋目前 Paper／Live 準備。
- `research/autonomous-funnel.md`：每週期最多 15 個 Idea、事前選最多 2 個正式 Candidate，強制揭露 Trial 與歷史資料重用。

研究 Workflow 主要屬 Agent Control Plane；研究產物若進入 Paper／Live 營運執行，仍必須經 Strategy Lifecycle、Portfolio、Risk、Release 與 Runtime Gate。

## Paper 與 Live Workflow

- `paper/experimental-paper.md`：通過 Tool Gate 與治理條件的策略進入 Experimental Paper；實際長時間執行可由已批准的 Go Operational Runtime 承接，但 Runtime 本身不授予 Paper 權限。
- `night/pre-session.md`、`night/intraday.md`、`night/post-session.md`：獨立 TMF 夜盤 15:00 至次日 05:00 的盤前決策、狀態驅動監控、04:45 至 05:00 分層強制歸零與收盤檢討；Agent 決策與 Runtime 執行責任依 Context／Policy／Manifest 分離。
- `live/readiness.md`：每個完整 Paper 週期後依六個證據領域判定；不設固定等待天數或筆數，第一次 Live 仍須人類批准。
- 例行投資與研究判斷寫入各自domain artifact；只有重大權限、資金、外部Contract、部署或Automation變更才依`rules/decision-change-control.md`處理。
- 策略只驗證實際Signal、Execution、Holding與Exit Exposure；平台Session能力在Operational Release另行驗證。
- Source、Policy、Context、Strategy Version與Release在有意義的批次邊界依`rules/version-control.md`同步，不為每份自動產生Artifact各自commit。

## 每日 Workflow

- `daily/research-daily-cycle.md`：尚無 Paper 合格策略時，由 Agent 每日執行 Market、Signal、Portfolio 現金決策與Report；不執行全Repository Audit。
- `daily/pre-market.md`：具備對應 Context 與生命週期資格後的盤前流程。
- `daily/intraday.md`：有部位或委託時的盤中監控；若由 Go Runtime 承接持續執行，仍必須遵守同一 Context、Risk、Broker 與停止條件。
- `daily/post-market.md`：帳務、Review 與盤後報告。
