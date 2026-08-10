# 平台開發三階段驗證規則

## 目的

平台開發採 `development → milestone_verification → operational_release` 三個明確階段。安全閘門不取消，但不得把營運發布級驗證重複套用在每一個局部開發步驟。

## 階段選擇

每個平台工作開始時先宣告唯一 `verification_stage`：

1. `development`：在已批准的 Architecture Scope、Decision、語言、Runtime 與外部契約內實作可回復的局部變更。
2. `milestone_verification`：一組可整合能力完成，準備宣稱離線里程碑、切換共享 Caller、修改共同 Seam／Contract，或結束一個開發批次。
3. `operational_release`：變更將進入 Automation、Paper、Live、Risk、Broker、正式部署或實際排程。

無法判定時不得自行降級；涉及交易權限或營運狀態一律使用 `operational_release`。

## Development

Development 的最低要求是：

- 確認變更仍位於已批准 Decision、Scope、Plan 與既有 Contract 內。
- 只讀取本次 Module、直接相依與相關測試；不得為了「完整」而預設載入全部歷史 Evidence。
- 執行受影響 Package 的編譯、單元測試或契約測試，以及格式與 `git diff --check`。
- 測試失敗、Contract 漂移、共享 Seam 需要改變或範圍不明時立即停止並升級階段。
- 可以在同一主 Thread 直接完成局部 `implementation_detail`；使用子 Agent時只需簡短回報，父 Agent重新讀取變更與執行目標測試即可收件。

Development 不要求每個子任務建立 Repository Handoff、Parent Report、全域掃描、完整 `go test ./...`、`go vet ./...`、`report audit`、獨立 Review、Operational Preflight 或 Operational QA。

Development 回報至少包含 `status`、`changed_paths`、`targeted_tests`、`blockers` 與 `next_step`；它不是營運 Evidence，也不取得放行權。

## Milestone Verification

里程碑驗證集中執行：

- 全部相關 Go 測試與 `go vet`。
- 外部 CLI／Evidence Contract parity 與必要的真實唯讀 probe。
- YAML／JSON、SHA-256、秘密掃描、格式與 Repository Audit。
- Standards／Spec Review與父 Agent aggregate verification。
- 版本控制同步；一個開發批次由父 Thread在里程碑邊界統一 commit、push 與驗證遠端 SHA。

只有此階段通過後才可宣稱 `offline_milestone_verified`。它不代表 Scheduler、Paper、Live 或投資效果已驗證。

## Operational Release

凡是可能進入 Automation、Paper、Live、Risk、Broker、正式部署或排程，除 Milestone Verification 外，仍必須完整執行：

- 版本化 Operational Preflight Manifest 與情境矩陣。
- 正式控制面同身分 Runtime Smoke、故障告警，以及該Release實際Exposure Scope的E2E。
- 未參與建置的 Operational QA，以及適用的Canary、Risk／Broker／Live Gate。

任何較低階段結果都不得冒充 `operational_ready` 或 Live 批准。

## Agent 與並行

- 新架構與重大取捨先規劃；已批准範圍內的小步驟不重跑規劃。
- Development在 write set無重疊、共享 Contract不被同時修改且依賴已滿足時可平行執行。
- 父 Agent重新讀取全部實際變更並重跑目標測試；不以子 Agent自評代替驗證。
- 完整測試、Review與Git同步在里程碑邊界集中執行一次。
- 不建立獨立的Parent Report schema、Handoff SHA binding、fanout batch或fan-in治理狀態機。

## Artifact 與掃描範圍

- 日常 Development 先使用 tracked diff 與明確路徑，例如 `git status --short --untracked-files=no`；不得把歷史 Runtime Evidence 的未追蹤數量當成目前程式變更。
- `workspace/automation/`、`workspace/qa/`、`workspace/release-preflight/`、`workspace/runs/`、`workspace/risk/`、`workspace/notifications/` 與 `workspace/memory/` 只有在本次工作直接影響它們或進入營運發布時才展開。
- Active 與 Historical Evidence 保留；Deprecated 封存；Unknown 隔離；只有可由來源確定重建且未被契約、Decision、Release、Handoff 或 Audit 引用的 `Disposable` 可刪除。
- `__pycache__`、`.pytest_cache`、`.ruff_cache`、coverage、build 與 dist 輸出預設為 Disposable；Runtime Evidence、Memory Index、Control-plane Receipt、Risk Decision、通知 Receipt 與 Preflight Trace 預設不是 Disposable。

## 升級條件

Development 出現下列任一情況，必須升級到 Milestone Verification 或 Operational Release：外部 Contract 改變、共享 Seam 改變、資料 Migration、Caller 切換、權限增加、營運狀態變更、Automation／Paper／Live／Risk／Broker／部署影響，或使用者要求正式完成／可上線結論。
