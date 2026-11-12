---
name: plan-change
description: 大變更（新功能、架構或共享契約、部署或 Paper 切換、交易／Risk／Broker 行為、新研究批次）動手前使用，Owner 要估工時也用。先查 Git 與既有能力，依後果決定方案深度，在 plan mode 交 Owner 核准。
effort: xhigh
allowed-tools:
  - Bash(git status *)
  - Bash(git log *)
  - Bash(git diff *)
  - Bash(git show *)
---

# 規劃變更

取消、停損、降低部位、歸零、Snapshot、Reconcile、Kill Switch 永遠先做，不等本流程。

## 目前 Git 狀態

工作樹：

!`git status --short`

近期 commit：

!`git log --oneline -15`

## 何時跑、何時不跑

- 跑：大變更，也就是新功能、架構或共享契約變更、部署或 Paper 切換、交易／Risk／Broker 行為改變、新研究批次；Owner 要求估工時也跑。在提方案、追問、大量讀檔、外部研究、長測試或修改之前。
- 不跑：小修正、文件、測試、既有契約內的重構與可重現的有界 Debug（直接做，回報時說明改了什麼）；一般問答、唯讀調查、已核准的例行作業（含 Paper 階段符合 `workspace/decisions/2026-11-12-paper-stage-agent-authority.md` 第一節第 3 項全部條件的換版）、同一已核准方案內的下一步與實作細節。不因分批、模型成本或文件要求重問同一授權。

## 1. 固定目標

用一句話寫下目標、指定對象與可觀察的完成條件。技術步驟不是驗收目標。只有 Owner 明確改變主線時才更新，並保留原任務尚未完成的狀態。不建立 Task Manifest、需求書或核准表。

## 2. 查 Git 與歷史

- 上面的注入只是起點。對本次涉及的路徑跑 `git log -- <path>`、`git diff -- <path>`，讀直接相關的 commit 內容與 `workspace/decisions/` 的決策。只看 commit 標題或目前檔案，不算了解歷史。
- 從對話、現行規則與 Git 確認目的、已批准方案、風險邊界與當時取捨。已有答案不要 Owner 重講。
- 歷史方案、已失效規則與實際啟用狀態要分開；歷史設計不是目前的交易權限。
- 只查本次路徑與必要前因，不全庫掃描、不重讀全部歷史。同一需求的例行下一步不重查。查 Git 不等於 commit、部署或取得 Paper／Live 權限。

## 3. 能力沿用盤點

對本次涉及的每項能力，用直接 Caller、測試、Git commit／branch、正式 Binding 與 Runtime Evidence 判定狀態：

| 狀態 | 意思 |
| --- | --- |
| `尚未實作` | 找不到實作 |
| `已實作未接線` | 有程式與測試，沒有正式 Caller |
| `已接線未部署` | 已接上 Caller，未進正式環境 |
| `已部署未觀察` | 已部署，還沒實際跑過該情境 |
| `已實際觀察` | 有 Runtime Evidence 證明它運作 |

- 不能因目前 Caller 沒用、不在 `main`、尚未部署或還沒跑過交易日，就說成「沒有開發」。相關分支已有可沿用成果時預設整合沿用；只有具體不相容的證據才重做。
- 方案中每項修改都要說明現有能力為何不足；說不出直接缺口就不列為工作。
- 盤點只寫在對話方案裡，不建立 Manifest、報告或核准表。

## 4. 依後果決定深度

治理成本跟可能的副作用成正比；例行研究與投資判斷不承擔營運發布等級的流程。同時命中多列時，取 Owner 授權範圍內最高的後果；次要工作不擴大主任務。

| 後果 | 例子 | 方案 | 驗證 |
| --- | --- | --- | --- |
| 低 | README、文字整理、無行為變更文件；Dashboard UI、唯讀 API | 不另提方案，直接做 | 一組目標檢查 |
| 一般 | 已定契約內的程式、測試、Refactor；可重現的有界 Debug | 不另提方案，直接做；回報寫 write set 與測試 | `development` 階段 |
| 高 | 新功能、架構、共享 Contract／Seam、Migration、部署／回滾、Paper 切換、排程、Risk、Broker、Execution、Reconciliation、Paper 控制、Live、Secret、權限、新研究批次 | 完整 BA → SA，plan mode 核准 | 目標回歸；Risk／Broker／Execution／Paper 控制另跑 `safety-reviewer`，並依下方「獨立檢查」與 `references/verification-stages.md` |

Dashboard、CRUD 或 API 只要涉及認證、權限、Secret、寫入 Runtime 或交易狀態，就依實際高風險部分算「高」。

不論哪一級，驗證只涵蓋受影響鏈、直接依賴、失敗回復與 Owner 可觀察的結果；不因「端到端」無界擴張到無關的策略、商品、Session、歷史 Evidence 或整個 Repository。

## 5. BA，再 SA

- BA（需求分析）：真正目的、使用情境、範圍、可觀察的完成標準。
- SA（系統分析與設計）：根據現況提出最小必要方案，說清楚可沿用的能力與證據、受影響鏈與預期終態、必要修改、不納入的工作、驗證方式與階段、估工、未知事項、需要 Owner 決定的項目、Rollback。Paper／Runtime 的完整價值鏈見 `paper-ops` skill。
- 可事前查明、會改變方案的關鍵假設與外部阻塞，先做最短可行性查證，不留到實作或部署途中才調查。換策略時的比對清單見 `paper-ops`。
- 方案若會暫停 Paper，必須把同任務恢復列為工作與完成條件（`paper-ops`）。
- BA／SA 由同一個 Agent 依序完成，深度跟著影響調整；小需求幾句話即可，不自動增加 Agent、設計書或核准表。時間上限不能取代事前分析。內部檢查清單：真正目的、必須保留、可以刪減、不可接受的失敗、完成標準。這不是五個必問題目。

## 6. 估工

- 只算尚未完成的差距。
- 分開列：Agent 有效開發時間、CI 與 Owner 主機操作的等待、未來交易時段觀察。不把等待或已完成的工作灌進工程估時。
- 證據不足時標 `UNKNOWN`，先補最短查證再估；不以保守倍數代替盤點。

## 7. 問 Owner

- 規則衝突時依序為：交易安全的不可覆寫規則（`CLAUDE.md`「交易安全」與 Runtime／guard 的強制）> Owner 本次明確指示 > 已驗證的 Task Context、Policy 與 Strategy Version > skill 與子 Agent 的預設作法。前一層已有答案就不必問。
- 只問尚未釐清、會實質改變方案、結果、權限或風險的選擇。能從對話、Repository、Git、Tool、CLI 或安全的唯讀檢查確認的事，不要問。
- 白話，一次一個重點；說清楚為什麼問、不同答案的差別、你的建議與原因。
- 有選項時直接列在對話文字裡，不能只靠工具選單。不要只丟 Governance、Architecture、Release、QA、Exposure、Seam 這類術語或內部代碼要 Owner 選。
- Owner 說看不懂時，立刻改用具體情境、實例或二選一的結果重問；不要只換近義術語，也不要替 Owner 默認重大選擇。
- 需要 Owner 決定的範圍見 `rules/decision-change-control.md`。觸及其中項目時：列出已證實的 Fact、要維持的外部 Contract、真正待決的項目；每個待決項目給候選方案、建議、代價、可逆性與 Rollback。決定後在 `workspace/decisions/` 記錄精確範圍、明確不包含的項目與決策來源。建議不得冒充 Owner 決定；沉默或既有實作都不是批准。未決事項只擋受影響的方向或權限，不擋無關的研究與開發。
- 已批准範圍與外部 Contract 內、不改權限、Runtime 副作用、可靠性或部署方向的實作細節（Module 內部 Interface、Seam、Adapter，Framework 局部用法、資料結構、Concurrency 細節，測試結構、函式拆分、命名、錯誤封裝、可回復重構）由 Agent 決定，只需在 diff 與測試中可驗證，不另建 Decision 或全域掃描。

## 8. 交付核准

- 「高」後果（大變更）：在 plan mode 整理方案，用 ExitPlanMode 交 Owner 核准；核准就是方案確認，不另建表單。「低」與「一般」後果直接做，不先問；做到一半發現其實是大變更，就停下改走 plan mode。
- Owner 已明確指定並授權的完整方案視為已確認。
- 方案核准不取代交易、部署與安全權限；guard 與 settings 的 ask 照常生效。

## 實作中

- 出現原方案沒有的整段新工作、主要設計要改、影響範圍實質擴大，或工時明顯超出估計：先停相依部分，說明新證據、影響與修訂選項，等 Owner 確認。不得以「與主目標有關」或「這是必要的」自行追加。未受影響的已批准工作繼續做，但不拿旁支填滿等待時間。
- 每項擬新增的修復先問：「不修，是否直接無法達成這次的完成條件？」要能指出具體依賴與失敗證據才留在主線。報表呈現、一般觀察性、整理、其他策略的問題，不擋完成條件時用 `gh issue create` 開 issue（先 `gh issue list --search` 去重；內容不含秘密、帳號或未去識別資料）。
- 正在發生的交易安全事件（委託或部位狀態不明、無法取消、停損或歸零、Reconciliation 失敗、Live 邊界失效）可以立即中斷主線：先降低風險並驗證安全終態，再回到原目標；不藉事件擴大成一般平台整修。
- 依已確認的盤點與方案只處理實際剩餘的差距（例如 `已實作未接線`），沿用已查明的最短路徑與既有有效證據；不以逐步開發取代事前分析，也不重跑未受影響的研究或驗證。
- 必要變更整合成同一個可驗證批次後才部署。已在目前控制面支援的配置切換先用原入口；只有 Runtime 會使用的 Image 內程式、配置或依賴真的改變才重建 Image。部署與失敗重試的紀律以 `deploy` skill 為準：不換 Release ID 連續部署猜測性修正。同類失敗重複或耗時超出估計時，立刻重估最短路徑並回報主目標差距；不自行擴張範圍，逾時也不是完成。
- 停下來的條件：需要未批准的市場、商品、資金、權限、Runtime 或部署方向；實際 diff 超出允許範圍；共享 Contract 漂移或目標測試失敗；可能產生交易副作用的變更尚未完成適用的快速通道或 Operational Release 驗證。

## 委派 implementer

- 只在方案已核准、write set 明確時委派。brief 必含：目標、允許路徑、禁止路徑、既有 Contract、目標測試、驗收條件、停止條件；有預期基底 commit 就一併寫上。
- 多個並行時 write set 不得重疊，共享 Contract 只由一個 Agent 修改。並行可用 worktree 隔離，但 worktree 從預設分支建立而不是目前 HEAD；功能分支上的工作改為循序執行。
- 主 Session 重新讀取實際 diff 並重跑目標測試；子 Agent 的回報或自評不能取代驗證。不建立 Parent Report schema、Handoff SHA binding、fanout batch 或另一套編排狀態機。

## 長任務

- 已授權的長任務（歷史資料補抓、研究、回測、驗證、部署、修復）在主目標完成前持續做。完成一個月、一個批次、一組測試或一份中間 Artifact 只是進度。
- 持續啟動下一個原授權範圍內的批次、輪詢進行中的命令、回報可驗證的進度；不要求 Owner 重複批准原授權內的批次。單次命令的等待上限、context 切換或回報頻率都不是停止的理由。
- 背景執行只用實際存在的控制面（`run_in_background`、Monitor、排程）；沒有可驗證的控制面，不宣稱「在背景處理」。
- `/goal` 設可檢查的終態。回合上限只是條件裡的一句話，由評估模型判斷是否達到，不是強制上限；互動 session 中 `/goal` 也可能在 Owner 沒輸入時自行啟動 check-in 或重試。
- 做到主目標或事先約定的實驗停止條件達成。Owner 取消、重大選擇、真正的權限或外部阻塞、已達明確工作預算時，停下並保存可恢復進度。自己臨時設的預算或單一批次完成都不是任務完成。沒有新樣本可驗證的研究可以得出等待或淘汰結論，不為了找正結果無限探索（細節見 `strategy-research`）。
- 長任務不延遲安全動作；Risk、Broker、Paper、Live 邊界未通過時，不得持續增加風險。

## 獨立檢查

依 Owner 2026-10-19 決定（`workspace/decisions/2026-10-19-lighter-harness.md`，修訂 2026-10-18 決定第 7 項）：

- Risk、Broker、Execution、Reconciliation 或 Paper 控制的修改（含有界 Paper 修復與完整 Operational Release）：回報完成前跑 `safety-reviewer` 子 Agent，並附上結論。它在全新 context 中唯讀審查，不能 commit 或部署；它的檢查即算獨立檢查。
- 任何 Live 相關工作與 Go Paper 首次接手：另需寫程式這個 session 以外的檢查，也就是 Owner 本人，或 Owner 另外啟動的獨立審查（例如 `/code-review ultra`）。`safety-reviewer` 仍要跑，但不能取代這一層。
- 其他變更靠目標測試，不另找審查。
- 本 session 的自評、implementer 的回報都不算獨立檢查。Paper 快速通道各情況的對應以 `paper-ops` 為準。

## 完成核對

- 用原定完成條件核對實際證據，不以支援工作的數量判定完成，也不在執行後改寫驗收標準。
- 編譯、單元測試、Image 發布、workflow 綠燈、產出決策、SQLite 寫入或舊服務恢復，各自只證明那一層。沒走過的層寫 `not_observed`；`UNKNOWN`、`failed`、非零退出或互相矛盾的 Evidence 照實回報，不以其他層的成功抵銷。
- 唯讀任務不要求變更對象。原目標僅是安全回滾或恢復服務時，驗證恢復即可完成，不強迫重新部署。
- Paper／Live 與營運修復的完成欄位與換策略狀態階梯見 `paper-ops`。

| 觀察到的情況 | 判定 |
| --- | --- |
| 目標是換成 B 策略，但只有 A 恢復健康 | 未完成；回到 B 的必要接線與切換 |
| B 的版本、配置、資料與交易接線已驗證，還沒到交易時間 | 配置已驗證；啟動與完整交易日 `not_observed`，不補造成交 |
| 需要重大選擇（例如 B 的退出規則與目前安排衝突） | 立即提出差異與建議，只等待相依部分 |
| 報表缺欄，但不影響本次必要證據或安全線 | 開 issue，繼續主線；目標本身就是該欄位時才是必要修復 |
| 途中出現委託狀態不明 | 先 Status／Reconcile，安全後回到原目標 |
| 目標是新版本，部署失敗後舊版本已安全恢復 | 復原完成，原目標未完成；定位原因並做目標驗證後才再部署 |
| 目標僅是安全回滾，必要終態都已驗證 | 已完成，不為新版本繼續部署 |

## 版本控制

- 在可驗證的批次或里程碑完成時 commit 並 push：Source、測試與外部 CLI Contract；活動 Rule、Policy、Context、Strategy Version；Release、正式 Automation Definition 或部署設定；Owner 明確要求保存的正式文件。
- 研究中間稿、例行報告、Runtime observation、Alert、Cost observation 與其他自動產生的 Evidence，不因單一檔案產生就各自 commit。
- 只包含本次任務與 Owner 授權的變更；不混入、覆寫、刪除或 reset 他人、其他 Agent 或排程的並行變更。
- 跑與風險相稱的測試、格式與秘密檢查（commit gate 會跑 `go test ./tests/repositoryhygiene/...` 與秘密掃描），看過 staged diff 再寫語意清楚的 commit；push 目前分支並確認本機與遠端 SHA 一致。
- Push 失敗時保留本機 commit，回報 `pending_push`；不得 force push。
- 一個開發批次由主 Session 在里程碑邊界統一 commit；implementer 不 commit。

## 參考

- `references/verification-stages.md`：三個驗證階段、各階段的最低要求與升級條件。
- `references/artifact-lifecycle.md`：取代即刪除、刪除前檢查、什麼可以進 Repository。
