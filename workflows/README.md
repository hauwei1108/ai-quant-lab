# Workflows

Workflow 是 Agent 的可執行工作順序。總控 Skill 依使用者意圖選擇 Workflow，逐步呼叫 CLI 並產生交接。

任何步驟缺少必要 CLI 時，必須標記 Tool Gap；不得用臨時程式取代正式 Tool。

組織記憶 Workflow：

- `memory/daily-memory-cycle.md`：在決策前依知識截止時間召回可驗證歷史，在完整週期後提出不具投資權的教訓候選。

平台開發 Workflow：

- `platform/plan-to-execution-model-separation.md`：由 Sol 規劃與 Freeze；Development以目標測試與輕量Receipt平行執行，Milestone集中做完整fan-in／Audit／Review，Operational Release才執行營運QA；未註冊的 Model alias 不得被 Thread 名稱默認啟用。

研究 Workflow：

- `research/strategy-pipeline.md`：Idea 到正式驗證的研究生命週期。
- `research/shadow-observation.md`：凍結策略後以 Engine Fingerprint 與每週批次累積長期前瞻研究證據；不送單、不改寫既有 Validation，也不阻擋目前 Paper／Live 準備。
- `research/autonomous-funnel.md`：每週期最多 15 個 Idea、事前選最多 2 個正式 Candidate，強制揭露 Trial 與歷史資料重用。

Paper 與 Live Workflow：

- `paper/experimental-paper.md`：通過Tool Gate的策略由Agent自主執行本地Paper，累積策略、成交、風控、對帳與通知證據。
- `night/pre-session.md`、`night/intraday.md`、`night/post-session.md`：獨立TMF夜盤15:00至次日05:00的盤前決策、狀態驅動監控、04:45至05:00分層強制歸零與收盤檢討。
- `live/readiness.md`：每個完整Paper週期後依六個證據領域判定；不設固定等待天數或筆數，第一次Live仍須人類批准。
- `governance/decision-impact-scan.md`：每一次人類或Agent決定、更新與例行投資判斷都必須執行；同步後重掃到未處理項目為零。
- `governance/session-coverage-gate.md`：已確認日夜盤／跨午夜 Scope 下，強制逐項處理 required Session；單一 Task Context 不得靜默縮減平台範圍。
- `governance/version-control-sync.md`：每個任務完成前檢查實質變更；驗證後commit並push，確認本機與遠端SHA一致。

每日 Workflow：

- `daily/research-daily-cycle.md`：尚無 Paper 合格策略時，由 Agent 每日執行 Market、Signal、Portfolio 現金決策、Report 與 Audit。
- `daily/pre-market.md`：具備對應 Context 與生命週期資格後的盤前流程。
- `daily/intraday.md`：有部位或委託時的盤中監控。
- `daily/post-market.md`：帳務、Review 與盤後報告。
