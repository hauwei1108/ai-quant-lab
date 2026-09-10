# 平台開發三階段驗證規則

## 目的

平台開發採 `development → milestone_verification → operational_release` 三個明確階段。安全閘門不取消，但不得把營運發布級驗證重複套用在每一個局部開發步驟。

## 階段選擇

每個平台工作開始時先宣告唯一 `verification_stage`：

1. `development`：在已批准的 Architecture Scope、Decision、語言、Runtime 與外部契約內實作可回復的局部變更。
2. `milestone_verification`：一組可整合能力完成，準備宣稱離線里程碑、切換共享 Caller、修改共同 Seam／Contract，或結束一個開發批次。
3. `operational_release`：變更將進入 Qualification、未單獨完成 Paper 的策略、增加商品／Session、無界或盤中 Agent 選策略、提高硬上限、Live、Risk／Broker／Execution 行為或一般正式排程。首次單日、固定單一策略日常 Experimental Paper，或 `rules/experimental-paper-fast-path.md` 定義的有界 Paper 策略名單，改走輕量入口。

無法判定時不得自行降級；涉及交易權限或交易營運狀態一律使用 `operational_release`。

## Development

Development 的最低要求是：

- 確認變更仍位於已批准 Decision、Scope、Plan 與既有 Contract 內。
- 只讀取本次 Module、直接相依與相關測試；不得為了「完整」而預設載入全部歷史 Evidence。
- 執行受影響 Package 的編譯、單元測試或契約測試，以及格式與 `git diff --check`。
- 測試失敗、Contract 漂移、共享 Seam 需要改變或範圍不明時立即停止並升級階段。
- 可以在同一主 Thread 直接完成局部 `implementation_detail`；使用子 Agent時只需簡短回報，父 Agent重新讀取變更與執行目標測試即可收件。

Development 不要求每個子任務建立 Repository Handoff、Parent Report、全域掃描、完整 `go test ./...`、`go vet ./...`、`report audit`、獨立 Review、Operational Preflight 或 Operational QA。

Development 回報先說明使用者主目標的實際狀態與剩餘必要工作，再列 `changed_paths`、`targeted_tests`、`blockers` 與 `next_step`；局部修改成功不能改寫為整個任務完成。主線、部署批次與重試判定依 `AGENTS.md`，不另建回報 schema。此回報不是營運 Evidence，也不取得放行權。

Dashboard UI／唯讀 API 依同一個 Dashboard check 入口驗證；發布只檢查該版本、服務終態及 Paper 隔離。它不因需要上傳映像而變成交易 Runtime 的完整 Operational Release。Host control 只跑程式包及受影響控制測試。固定交易規則、Risk／Broker 或交易狀態變更仍走原分流。

## Milestone Verification

里程碑驗證集中執行：

- 全部相關 Go 測試與 `go vet`。
- 外部 CLI／Evidence Contract parity 與必要的真實唯讀 probe。
- YAML／JSON、SHA-256、秘密掃描、格式與 Repository Audit。
- Standards／Spec Review與父 Agent aggregate verification。
- 版本控制同步；一個開發批次由父 Thread在里程碑邊界統一 commit、push 與驗證遠端 SHA。

只有此階段通過後才可宣稱 `offline_milestone_verified`。它不代表 Scheduler、Paper、Live 或投資效果已驗證。

## Operational Release

既有範圍內的有界修復，先依 `rules/experimental-paper-fast-path.md` 專節分流；安全路徑仍須目標回歸與獨立檢視，不套用不相干的完整平台驗收。

凡是可能進入 Qualification、擴大 Paper、Live、Risk／Broker 行為、部署交易 Runtime 或一般排程，除 Milestone Verification 外，仍必須完整執行：

- 版本化 Operational Preflight Manifest 與情境矩陣。
- 正式控制面同身分 Runtime Smoke、故障告警，以及該Release實際Exposure Scope的E2E。
- 未參與建置的 Operational QA，以及適用的Canary、Risk／Broker／Live Gate。

任何較低階段結果都不得冒充 `operational_ready` 或 Live 批准。

首次單日、固定單一策略日常 Experimental Paper，或有界 Paper 策略名單，不宣稱 `operational_ready`，依 `rules/experimental-paper-entry.md` 與 `rules/experimental-paper-fast-path.md` 驗證五條安全線、核心安全測試與同 Runtime 無委託演練後進場。單日模式當日後暫停；日常模式只在安全終態不明時跨日暫停。

## Agent 與並行

- 新架構與重大取捨先規劃；已批准範圍內的小步驟不重跑規劃。
- Development在 write set無重疊、共享 Contract不被同時修改且依賴已滿足時可平行執行。
- 父 Agent重新讀取全部實際變更並重跑目標測試；不以子 Agent自評代替驗證。
- 完整測試、Review與Git同步在里程碑邊界集中執行一次。
- 不建立獨立的Parent Report schema、Handoff SHA binding、fanout batch或fan-in治理狀態機。

## Artifact 與掃描範圍

- 日常 Development 先使用 tracked diff 與明確路徑，例如 `git status --short --untracked-files=no`；不得把歷史 Runtime Evidence 的未追蹤數量當成目前程式變更。
- `workspace/automation/`、`workspace/qa/`、`workspace/release-preflight/`、`workspace/runs/`、`workspace/risk/`、`workspace/notifications/` 與 `workspace/memory/` 只有在本次工作直接影響它們或進入營運發布時才展開。
- 新項目取代舊項目時，負責該變更的工作必須同次刪除舊檔案、引用、測試、文件與產生器。一般項目經引用、Runtime reader、測試及現行流程檢查後仍找不到用途，就從目前工作樹刪除；Risk、Broker、Secret、Kill Switch、Live、fail-closed 與資料庫 migration 必須先驗證安全承接，不得靠機率刪除。
- `__pycache__`、`.pytest_cache`、`.ruff_cache`、coverage、build、dist、log、暫存 export 與重複鏡像皆為 Disposable。Go Runtime 的 Agent Decision、Paper、Risk、Broker、Reconciliation、Review 與 Runtime Event 以 SQLite 為永久、append-only 主資料源；錯誤以新增更正紀錄處理，不覆寫或刪除原紀錄。只有明確備份、QA 或 Qualification 批次才建立暫時匯出，目的完成後由產生它的工作移除。
- Repository 只保留原始碼、測試、schema、migration、現行政策、現行決策及人工整理且仍有效的研究文件。歷史只存在 Git commit；不得建立目前分支的 archive、副本或逐事件 Evidence 鏡像。

## 升級條件

Development 出現下列任一情況，必須升級到 Milestone Verification 或 Operational Release：外部 Contract 改變、共享 Seam 改變、資料 Migration、Caller 切換、權限增加、營運狀態變更、Automation／Paper／Live／Risk／Broker／部署影響，或使用者要求正式完成／可上線結論。
