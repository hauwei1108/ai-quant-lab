# Experimental Paper 快速通道

## 目的

讓 Experimental Paper 盡快暴露真實交易日的資料、決策、委託、風控與收盤問題，同時守住 `rules/experimental-paper-entry.md` 的五條安全線。本規則適用於固定單一策略，以及符合下列條件的 Paper 策略名單；兩者都不等於 Qualification、Live 或提高風險。

## 共同最短流程

1. 比對活動 Context 與本次差異，確認沒有增加商品、Session、交易權限、口數、損失上限，且沒有改變 Broker／Risk／Execution 行為。
2. 只執行受影響功能的目標測試與五條安全線所需的核心安全測試；非相關測試、未使用的 Session 能力、策略獲利證明與完整獨立 Operational QA 不列為放行條件。
3. 只有交易 Runtime Source 或其依賴改變時才重建並發布精確 Image；只改 GitHub Workflow、Prompt 或不進入交易 Runtime 的控制面時，不重建相同 Runtime。
4. 對最終候選執行一次同 Runtime、零委託控制演練。盤前與盤中屬同一候選時共用完全相同的活動 Context，不為等價內容重建 Context。
5. 啟用後確認正式排程已啟用、Simulation 與 Live 關閉狀態正確、Runtime／SQLite 可追查；達成後即進入日常 Paper，不追加 Frozen QA Plan、獨立 QA 或額外 Canary 天數。

候選修正只有在改變交易 Runtime Source、活動 Context、策略版本或五條安全線時，才重跑直接受影響的建置、測試或演練。已知但不突破安全線的資料品質、通知、觀察性或策略表現問題，保留 Log 後繼續日常 Paper。

## 既有範圍內的有界修復

依 2026-09-08 Owner 決定，修復的驗證範圍以預期交易與安全行為判定，不以修改到 Broker／Risk／Execution 檔案或函式名稱判定。只有全部符合下列條件，才能使用本節：

- 固定策略、商品、Session、Broker、Simulation／Live 隔離、口數與損失硬上限保持原批准範圍。
- 不新增進場、反向、重送、平倉或策略選擇能力；不改變 Signal、下單規格、Authorization、停損條件或原批准的退出規則。
- 修改是恢復既有契約可執行，例如正確辨識原委託、避免並行刪除、保存每次安全操作的紀錄；不能僅以「修 bug」為由認定符合。
- 明確列出實際受影響鏈、不可接受的失敗及解除阻塞所需證據，並完成目標回歸。涉及取消、歸零、對帳、冪等或安全證據的修復，必須由未修改受測物的獨立人員／Agent 檢視本次差異與原始結果。
- 最終 exact image／Context 在正式 AWS 控制面完成零交易演練；必要的 Cycle、Claim、Heartbeat、Terminal、重複拒絕及 SQLite 事件鏈檢查使用隔離資料庫，結果追加至正式 SQLite，不建立正式交易 Cycle 或 DayResult。
- 恢復前確認近期模擬部位與相關既有委託狀態；五條安全線任一無法證明，保持暫停並指出該項最短修復步驟。單獨零部位不代表沒有掛單。

本節採受影響安全驗證與獨立檢視，不要求舊平台身分收據、Frozen QA Plan、無關 Session 或額外 Canary 天數，不宣稱 `operational_ready`。未實際觀察的委託、成交、持倉與完整日盤標記 `not_observed`。無法證明符合本節，或實質新增／改變交易或風險能力時，回到完整 Operational Release。

## 固定策略模式

活動 Context 只允許一個固定策略時，沿用既有商品、Session、硬風險上限與每日歸零。固定策略的日常延續或不影響五條安全線的調整，不升級成完整 Operational Release。

## 開盤前由 Agent 選策略的模式

只有全部符合下列條件，才是本快速通道所稱的「Paper 策略名單」，不是無限制讓 Agent 任選策略：

1. 名單內每個策略必須具有版本凍結、身分相符的 AWS Development 研究准入與可執行的 Signal／Entry／Exit／成本／風險契約，或可驗證的既有 Paper 觀察。依 2026-09-15 Owner 決定，尚未完成 Paper 成交不阻止首次納入；不得虛構過往成交，也不把首次准入當成 Qualification 或 Live 資格。
2. 名單是 `rules/paper-roster.yaml`，每個策略一行（ID、版本、lane、出手方式）。名單內的日盤策略只交易 TMF 日盤。每個策略最多一口、各自最大計畫損失 TWD 4,000（`workspace/decisions/2026-10-29-independent-strategy-contract-cap.md`）；日盤 lane、multi-day lane 與帳戶的總口數和總計畫損失由名單的策略數推導（每策略 1 口、4,000），依 `workspace/decisions/2026-11-01-paper-caps-scale-with-strategy-count.md` 不得超過日盤 6、multi-day 3、帳戶 9 口與 TWD 36,000，仍受已驗證權益 11.25% 截斷；建版時主機算出的 08:15 候選名單必須與名單一致。帳戶只持各策略的淨部位，每張委託 1 口；日盤 lot 每日收盤前歸零、Simulation only 與 Live 關閉。multi-day lane 每個策略最多一口、依 `rules/tmf-multi-day-paper-1.8.0.yaml` 與該策略凍結契約持有，進場由名單指定的 Runtime 固定產生器在日盤進場分鐘先於日盤 lot 執行。出手方式為 `opening_weakness` 的日盤策略是日盤 lane 自己的固定產生器：只在 09:01 那一分鐘依 09:00 前的 TX 分鐘棒進場放空，13:40（結算日 13:25）自己平倉，13:43 的日盤歸零兜底。
3. Runtime 約在 08:15 以固定規則只使用上一個已完成交易日及當時已知資料判斷 Regime；不得使用當日尚未發生的資料。
4. 每個交易日開盤前，程式依名單內每個策略自己的凍結規則與當日 Regime 判斷該策略要不要交易及方向；每個策略各自記帳、各自停損。盤中不得新增部位或改變方向，只能維持或降低風險至歸零。
5. 單一策略不符條件、不在名單內、評估無效或不能證明符合 Regime 時，只有該策略當日空手；全部策略空手時當日 cash，不得發布 Paper 委託；下一個交易日照常再試。
   共用 Regime 必要資料失敗仍整體 cash；候選專用資料失敗只使依賴該來源的候選不可選，
   其他資料完整候選照原資格與風控繼續。失敗集合必須綁入不可變輸入，接收端重新檢查，
   盤中沿用已接受的盤前限制，不因殘留或新補資料重新啟用候選。
6. 每天至少記錄 Regime、每個策略的判斷與原因、是否交易、各策略與帳戶損益、收盤是否零部位及問題。一天完整留下這些紀錄且安全收盤，即足以確認選擇流程可日常運作；不要求當天一定成交、獲利或連跑三天。

只有委託、部位、停損、歸零或對帳的安全終態不明，才暫停未來 Paper。資料不足、沒有合適策略、決策排程延遲或當日選擇失敗但尚未建立曝險時，只讓當日 cash，不停掉下一個交易日。

## 升級邊界

下列變更仍必須走受影響範圍的 Operational Release 與獨立 QA：增加商品或 Session、提高硬風險上限、允許盤中換策略、實質新增或改變 Broker／Risk／Execution 交易及風險能力、Qualification 或 Live。有界修復只適用本文件上一節列明的全部條件。

`rules/experimental-paper-entry.md` 仍是五條安全線與既有固定策略 Release 的基礎契約。該規則所稱需要完整 QA 的「讓 Agent 選策略」，不包含本規則明確限定的 Paper 策略名單。

2026-09-15 的夜盤與跨日擴充依 `workspace/decisions/2026-09-15-experimental-paper-candidate-expansion.md` 與既有多日風險政策實作；它們不因日盤候選通過而自動啟用，也不反向阻止同能力日盤候選。
