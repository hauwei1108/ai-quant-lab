# 平台規劃與執行 Workflow

## 目的

讓重大方向先由人類確認，已批准範圍內的實作則由 Agent 直接完成。Agent 交接是協作訊息，不是獨立治理平台。

## Development

適用於已批准 Scope 與外部 Contract 內的局部、可回復變更：

1. 說明目標、允許路徑、禁止範圍與目標測試。
2. 若使用多個 Agent，write set 不得重疊；共享 Contract 由單一 Agent 修改。
3. Agent 完成變更後回報 changed paths、測試、blocker 與下一步。
4. 父 Agent 重新讀取實際 diff並重跑目標測試。
5. Contract、權限、部署或 Scope 漂移時停止並升級。

Development 不需要 Repository Handoff、Parent Report、Handoff SHA、fanout batch、commit／remote binding、全域 Audit或 Operational QA。

## Milestone Verification

一組能力完成或共享 Caller／Contract 準備切換時：

1. 執行全部相關測試、編譯、靜態檢查與 Contract parity。
2. 檢查秘密、格式、Migration、回滾與實際 diff。
3. 由未直接實作的人員或 Agent檢查重要 Contract與安全假設。
4. 在同一里程碑集中 commit、push並驗證遠端 SHA。

里程碑只證明離線能力，不代表 Scheduler、Paper、Live 或投資效果。

## Operational Release

只有變更可能送單、取消、改變 Risk／Broker 行為、啟用正式排程、部署交易 Runtime 或改變 Paper／Live 權限時才進入：

1. 固定 executable、Runtime config、Context、Strategy、Risk、Broker與部署身分。
2. 執行實際 Exposure Scope所需的 Preflight、正式 Runtime Smoke、故障恢復與 E2E。
3. 由未參與建置的 Operational QA 作出放行或拒絕判定。
4. Live 仍需獨立人類批准。

文件、研究報告、成本紀錄、純測試重構或無交易副作用的 Workflow 調整，不因名稱提到 Paper／Risk／Broker 就自動升級 Operational Release。

## 停止條件

- 需要未批准的市場、商品、資金、權限、Runtime或部署方向。
- 實際 diff 超出允許範圍。
- 共享 Contract 漂移或目標測試失敗。
- 變更可能產生交易副作用但尚未進入 Operational Release。
