# 平台規劃與執行 Workflow

## 目的

依 `AGENTS.md`「新需求與設計變動 Grill 鐵律」先完成能力沿用盤點、BA 需求分析與 SA 系統分析／設計，讓 Owner 確認方案後，再由 Agent 完成實作與驗證。這是所有新需求的常態方式；深度依影響調整，不額外建立角色、文件或核准平台。已確認方案內的實作細節直接處理，既有授權與緊急安全例外沿用該鐵律。

## Development

適用於已批准 Scope 與外部 Contract 內的局部、可回復變更：

1. 依已確認的能力盤點與 BA／SA 方案，固定使用者目標、指定對象與完成條件，只處理 `已實作未接線` 等實際剩餘差距，沿用已查明的最短實現路徑及既有有效證據；不得以逐步開發取代事前分析，也不得重跑未受影響的研究或驗證。
2. 若使用多個 Agent，write set 不得重疊；共享 Contract 由單一 Agent 修改。
3. 修改前逐項確認 write set 直接服務此次完成條件；無直接依賴的改善只留 ISSUE。完成變更後先回報主目標狀態與剩餘工作，再列 changed paths、測試與 blocker。
4. 父 Agent 重新讀取實際 diff並重跑目標測試。
5. 發現原方案外的整段工作、主要設計改變、Contract／權限／部署／Scope 漂移或工時明顯超出估計時，依 `AGENTS.md` 先說明並修訂方案，只停止相依部分；Owner 確認前不自行追加。原方案內的局部修正與既有驗證分流不因此擴大。

Development 不需要 Repository Handoff、Parent Report、Handoff SHA、fanout batch、commit／remote binding、全域 Audit或 Operational QA。

## Milestone Verification

一組能力完成或共享 Caller／Contract 準備切換時：

1. 執行全部相關測試、編譯、靜態檢查與 Contract parity。
2. 檢查秘密、格式、Migration、回滾與實際 diff。
3. 由未直接實作的人員或 Agent檢查重要 Contract與安全假設。
4. 在同一里程碑集中 commit、push並驗證遠端 SHA。

里程碑只證明離線能力，不代表 Scheduler、Paper、Live 或投資效果。

## Operational Release

只有變更可能送單、取消、改變 Risk／Broker 行為、啟用正式排程、部署交易 Runtime 或改變 Paper／Live 權限時才進入。先依 `rules/experimental-paper-fast-path.md`判斷 Experimental Paper 與既有範圍內的有界修復；符合者沿用該文件唯一分流，不套用下列完整 QA 流程。其餘依以下步驟：

1. 固定 executable、Runtime config、Context、Strategy、Risk、Broker與部署身分。
2. 執行實際 Exposure Scope所需的 Preflight、正式 Runtime Smoke、故障恢復與 E2E。
3. 由未參與建置的 Operational QA 作出放行或拒絕判定。
4. Live 仍需獨立人類批准。

文件、研究報告、成本紀錄、純測試重構或無交易副作用的 Workflow 調整，不因名稱提到 Paper／Risk／Broker 就自動升級 Operational Release。

## 部署與重試

把本次必要變更整合成一個已驗證候選，再走既有發布流程；不增加獨立核准表或另一套 Release Gate。已在目前控制面支援的配置切換，先使用原入口；只有 Runtime 會使用的 Image 內程式、配置或依賴確實改變才重建 Image。

候選版本與 Binding 必須在建置前一致，發布對應已驗證的 Source。發生失敗時先核對錯誤、實際活動版本與復原狀態，針對原因完成目標回歸再重試；不得僅換版本號重送。重複失敗或超出預估時，重新判斷最短路徑並回報主目標差距，仍遵守原工作範圍與同任務恢復義務。

## 交付核對

用原定完成條件核對實際證據，不以支援工作數量判定完成。以下為同一規則的情境檢查，不要求另建報告：

| 已觀察情況 | 正確判定與下一步 |
| --- | --- |
| 使用者要換成 B 策略，但只有 A 策略恢復健康 | B 尚未切換，主目標未完成；回到 B 的必要接線與切換，不以 A 的健康結案。 |
| B 的指定版本、正式配置、必要資料與交易接線已驗證，尚未到預定時間 | 配置切換已驗證，實際啟動與完整交易日仍未觀察；依原定完成條件回報，不要求補造今日成交。 |
| B 的退出規則與目前安排衝突，需要重大選擇 | 立即提出差異與建議，只等待相依部分；不能先修報表或換一個未批准的策略規則。 |
| 報表有缺欄，但不影響本次必要交易證據或安全線 | 記錄 ISSUE，繼續主線；若使用者目標本身是修該欄位，則是必要修復。 |
| 任務途中出現委託狀態不明 | 先 Status／Reconcile 等必要安全處置，確認安全後回到原目標。 |
| 原目標是切換新策略或發布新版本，部署失敗後舊版本已安全恢復 | 復原完成，原目標仍未完成；定位原因與目標驗證後才能再次部署。 |
| 原目標僅是安全回滾並恢復舊版本，必要終態均已驗證 | 原目標已完成，不為追求新版本而繼續部署。 |

這些情境用於 Agent 自查與必要的獨立檢視；文字存在或情境推演通過，都不代表對話已受程式強制攔截。

## 停止條件

- 需要未批准的市場、商品、資金、權限、Runtime或部署方向。
- 實際 diff 超出允許範圍。
- 共享 Contract 漂移或目標測試失敗。
- 變更可能產生交易副作用但尚未完成適用的快速通道或 Operational Release 驗證。
