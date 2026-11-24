# 一個策略一個 bot：dry run 改法

目標：台指期每個策略各自一個 bot 做 dry run（本機模擬成交、各自記帳、互不影響），Owner 可以用「加一個設定檔、開一個 bot」加策略；完成條件是 7 個策略各有一個 bot 在主機上連續跑滿 5 個交易日、每天都有判斷紀錄，而且沒有任何一個 bot 的問題停掉其他 bot。

決定書：`workspace/decisions/2026-11-13-one-bot-per-strategy-dry-run.md`、`workspace/decisions/2026-11-13-bot-host-actions-and-market-service.md`（bot 上主機的三個動作與行情服務）。給 Owner 看的方案文件：https://claude.ai/artifact/DCcUD7RDWaLpr3Tfs2Zw3W 。

## 三層

1. 策略外掛（`tools/bot/lib/strategies/`）：只回答進場與出場，不知道別的策略。訊號沿用 `backtest signal`。
2. 模擬或實單的開關（設定檔 `mode`）：現在只有 `simulation`。
3. 下單閘門（Risk 加 Broker Tool）：只在實單用，還沒做；現行 `internal/paperrisk`、`tools/broker`、Host Broker gateway 留給它。

## 階段

| 階段 | 內容 | 狀態 |
| --- | --- | --- |
| 1a | bot 骨架（設定、帳本、模擬成交、停損、STOP 檔、CLI）＋ D1 外掛＋測試 | PR #289 已合併 |
| 1b | bot 上主機：唯讀行情服務（`market serve`）、主機的開、關、查 bot 三個動作、指令單範本 | 完成：2026-11-17 13:55 換上主機（main 68f4dc8，指令單第 8 版），D1 的 bot 14:04 開 |
| 2 | 其餘 6 個策略的外掛與設定檔；總表進 Dashboard；LINE 通知改接 bot | 6 個策略的外掛與設定檔隨 2026-11-17 那一版上主機：S3 與類股相對強弱（`daily_open`）、T1、B1、E1（`multi_day`）、夜盤價格衝擊（`night_session`）。bot 每天開兩個：11/18 S3、T1；11/19 B1、夜盤；11/20 E1、類股（14:37、14:39 開，七個開齊；同日 14:29 換上 `paper-aws-20261120-taiex-723499ec`，其餘五個 14:31～14:35 在新映像上重開）。Dashboard、LINE 未做 |
| 3 | 新舊並行 5 個交易日；之後問 Owner 要不要關現行 Paper，並清掉不再用的程式 | 關舊 Paper 完成，清程式未做：Owner 2026-11-17 選「資料補好、bot 開齊就關」（資料工作 2026-11-18 上主機，`2026-11-17-bot-data-sync.md`）；七個 bot 2026-11-20 開齊。舊 Paper 2026-11-23 10:53 空手查永豐逾時被鎖，Owner 2026-11-24 09:35 選「就此關掉舊 Paper」，09:36 `complete-recovery` 清鎖、排程保持關著（`2026-11-24-old-paper-closed.md`）。清掉不再用的程式另提方案 |
| 4 | 下單閘門與 Live 前的下單路徑驗收（另提方案） | 未做 |

## 1b 查核結果（2026-11-13）

- 執行環境：bot 用主機現行的 Runtime 映像另開容器（`aiql-bot-<名稱>`），不用 gateway 的 venv；容器沒有網路、秘密與 gateway 的 socket，檔案系統唯讀，主機上只寫得到自己的資料夾。
- 行情不走 Host Broker gateway。原本寫的「共用現有的行情讀取」查核後行不通：gateway 每讀一次報價就重新登入永豐一次（永豐同一個人最多 5 條連線、每天登入 1000 次，額度和 Owner 其他程式共用）；gateway 一次只服務一個請求，而且是現行 Paper 送單與停損的通道；它的行情命令靠 Paper 當天建立的檔案。Owner 同意改成主機上一個常駐的唯讀行情服務，登入一次給所有 bot 共用（`tools/market/CLI.md`「行情服務」）。
- D1 的訊號要讀 TX 日線，現在由現行 Paper 盤前的 `market data ensure` 同步。並行期間 bot 唯讀掛載 Paper 的行情資料夾；關掉現行 Paper 之前 bot 要有自己的同步。
- D1 的 `market opening-window` 在現行 Paper 每天都以 `internal_error` 失敗（PR #284 加了紀錄，11/16 看原因）。行情服務用同一段程式，這個 bug 不修，D1 的 bot 也會每天記「讀不到開盤區間」。
- 開第一個 bot 之前，要向 Owner 確認他其他使用永豐的程式佔了幾條連線。程式也照這一條擋：行情服務的 Context 沒有那個數字與記錄它的 Decision 時，服務不登入、`bot-start` 不開 bot。2026-11-15 Owner 確認主機以外只有網格主機；Agent 讀網格的程式算出它最多同時 2 條，Context 記 2，加上這台主機的 3 條剛好是永豐的上限 5 條（`workspace/decisions/2026-11-15-owner-shioaji-connections.md`），隨下一次換版生效。要人手動執行才會多登入一次的動作（網格主機手動下指令、這台主機的 `run-host-tool` 歷史行情讀取），有 bot 在跑的平日 08:30 到 15:15 不執行。
- `safety-reviewer` 找到的問題與處理：bot 可寫資料夾裡的子目錄原本另外掛進容器，容器把它換成連結後重啟就能寫到主機別處（用真的 Docker 重現），改成記憶體目錄、主機上只給帳本一個資料夾；容器改成唯讀檔案系統；bot 與行情服務加上記憶體與行程上限、處理器權重低於 Paper；`bot-status` 只轉交 bot 回報裡的數字與代碼；開盤區間請求限制時間範圍與每日總次數；只有 Market Tool 自己的錯誤碼會傳給 bot；服務啟動當下就比對現行版本。只寫進說明、沒有改程式的：金鑰或啟動檔不在時服務每 10 秒重啟一次、`bot-start` 的「換版做到一半」只在開始時看一次、一個不送請求的連線會讓其他 bot 各多等最多 5 秒。沒做的：開盤區間的次數不跨重啟保存、服務不向永豐查自己的用量。

## 其餘策略的外掛（階段 2）

| 策略 | 進出場 | 狀態與還缺什麼 |
| --- | --- | --- |
| S3 連跌三天做多 | 08:47 進、13:43 出 | 已寫好：外掛 `daily_open`、設定檔 `strategies/bots/s3-three-down-days.yaml`。訊號走 `backtest signal`，讀的日線和 D1 相同，不用新資料。和研究、舊 Paper 的差別見 `tools/bot/CLI.md`。D1 的 bot 在主機上看過一個交易日後才開它 |
| 類股相對強弱 | 08:47 進、13:43 出，多空都做 | 已寫好：沿用外掛 `daily_open`，設定檔 `strategies/bots/sector-relative-strength.yaml` 多打開三關。訊號走 `backtest signal`，而且要是用前一個交易日的資料算的。市場狀態（凍結規則 0.1.2 只在 Sideway、波動 Low 或 Normal 時進場）照 `rules/market-regime/tmf-daily-3.0.0.yaml` 用 `market summary`、`market indicators` 算（`tools/bot/lib/strategies/regime.py`），和舊 Paper 自 2026-10-29 起由 Runtime 算的是同一份規格、同一組數字，不是 AI 判斷；可以進場的狀態讀凍結的策略版本。開盤價順著進場方向跳空超過 10% 不進場，開盤價取自行情服務的報價。日線與類股報酬指數並行期間讀舊 Paper 同步的那一份。和研究、舊 Paper 的差別見 `tools/bot/CLI.md` |
| T1 通道突破、B1 期現價差 | 08:47 進、持有多日，第 N 個交易日 15:00 出 | 已寫好：外掛 `multi_day`、設定檔 `strategies/bots/t1-channel-breakout.yaml`、`b1-basis-deviation.yaml`。訊號走 `backtest signal`；契約、到期前的安全日與持有天數照行事曆算，和舊 Paper（`portfolio_multi_day.go`）同一套規則；停損日盤夜盤都看；持有中的每個交易日記一筆 `position_held`；持有中只在有盤的時段問行情。B1 另外要讀 TX 分鐘線、加權指數收盤與前一日 14:00 的期現價差擷取（現在由舊 Paper 的排程抓，bot 唯讀掛載）。和研究、舊 Paper 的差別見 `tools/bot/CLI.md` |
| E1 月初做多 | 月底 08:47 進、持有 4 個交易日 | 已寫好：同一個外掛，`entry_rule: month_end`，設定檔 `strategies/bots/e1-turn-of-month.yaml`。月底與到期判斷只看行事曆，不執行訊號程式 |
| 夜盤價格衝擊 | 15:00 進、隔天 04:50 出，多空都做 | 已寫好：外掛 `night_session`、設定檔 `strategies/bots/night-price-shock.yaml`。訊號走 `backtest signal`，它要當天完整日盤的近月與次月分鐘 K 棒：並行期間 bot 不自己向永豐抓，讀舊 Paper 每天 15:00 夜盤開盤那一步抓好的 `session-evidence/tmf-<日期>-<release>.json`（唯讀掛載，和 B1 讀 14:00 的期現價差檔同一種做法），所以行情服務不用多一種請求、沒有要 Owner 決定的事；舊 Paper 那天沒抓到，bot 當天空手並記下原因。關掉舊 Paper 之前 bot 要有自己的擷取，那時才是行情服務的第四種請求，要問 Owner。對照舊 Paper 的程式後確認：這個策略的市場狀態是訊號程式自己算的（凍結版本寫明的 `rules/market-regime/tmf-daily-1.0.0.yaml`，TMF 日盤收盤算到當天為止），舊 Paper 的夜盤進場用的也是這個答案（只收 Bull 而且合格，送單時信心記 1.0），不是日盤策略用的那一份 3.0.0；bot 核對答案裡的市場狀態是凍結版本寫明可以進場的（Bull 配 Normal 或 High）。停損 384 點、04:50 出場都和舊 Paper 相同（凍結規則沒有停損、05:00 收盤歸零）。和研究、舊 Paper 的差別見 `tools/bot/CLI.md` |

## 驗證

- 1a：`python -B -m unittest tools/bot/tests/test_bot.py`、`python -B -m unittest discover -s tests/harness`、`go test ./tests/repositoryhygiene/...`。
- 1b：`python -B -m unittest tools.bot.tests.test_bot tools.market.tests.test_service tools.market.tests.test_serve_command tests.cloud.test_market_service_launcher tests.cloud.test_deployment_contract tests.cloud.test_agent_deploy tests.cloud.test_release_scope`、`go test ./internal/papercontrol/... ./cmd/...`。
- 2（S3）：`python -B -m unittest tools.bot.tests.test_bot`。其中一組測試用真的訊號程式（`backtest signal` 的 `main`）配合成的 TX、TMF 日線，確認外掛送的參數它收、它回的答案外掛看得懂；另一個測試真的起子行程。把外掛、訊號呼叫、設定檢查與 S3 設定檔一處一處改壞 89 處，每一處都有測試失敗（第一輪 83 處有 4 處沒被抓到，補測試後重跑那 4 處，再加 6 處新補的路徑，都抓到）。
- 2（T1、B1、E1）：`python -B -m unittest tools.bot.tests.test_bot`。契約、離最後交易日幾個交易日、抱幾天、哪一天出場，對過舊 Paper 自己測試裡寫死的答案（`cmd/quant-cloud-runtime` 的 `portfolio_*_test.go`）；T1 與 B1 各有一組測試用真的訊號程式（`backtest signal` 的 `main`），T1 配合成的 TX、TMF 日線，B1 把「讀 TX 分鐘線、加權指數收盤與期現價差擷取檔」那一步換成合成的價差序列，其餘都是真的。把外掛、行事曆、引擎的留倉紀錄與有盤時段、設定檢查與三個設定檔一處一處改壞 214 處，每一處都有測試失敗（第一輪 206 處有 10 處沒被抓到，補測試後重跑那 10 處，再加 8 處，都抓到）。B1 在 bot 的容器裡讀不讀得到那三份資料、留倉過夜、夜盤的報價，都是 `not_observed`。
- 2（類股相對強弱）：`python -B -m unittest tools.bot.tests.test_bot`。市場狀態對過舊 Paper 自己測試裡的算例（`internal/paperday/regime_shadow_test.go`），可以進場的狀態逐一和 `strategy evaluate` 的 `regime_allows_signal` 比過（6 種寫法各 18 個狀態）；規格檔的路徑與雜湊、指標清單和舊 Paper 的 Go 程式裡寫的相同（有測試釘住）。一組測試用真的訊號程式（`backtest signal` 的 `main`）與真的行情指令（`market summary`、`market indicators` 的 `main`）配合成的 TX、TMF 日線，類股報酬指數把「讀檔」那一步換成合成的序列；另一個測試真的用子行程跑兩個行情指令。把市場狀態、外掛、報價的開盤價、行事曆、共用的執行函式與設定檔一處一處改壞 239 處，238 處有測試失敗（第一輪有 4 處沒被抓到，補測試後抓到 3 處；剩 1 處改了不影響行為：70 百分位是不是正數，「30 百分位是正數而且不大於 70 百分位」已經涵蓋）。訊號程式加兩個行情指令在 bot 的容器裡跑不跑得動、要多久，報價裡的開盤價在 08:47 是不是當天日盤的，都是 `not_observed`。
- 2（夜盤價格衝擊）：`python -B -m unittest tools.bot.tests.test_bot`（177 個，其中 41 個是這一批加的）。對訊號答案的檢查逐項對過舊 Paper 收夜盤訊號的程式（`internal/papercontrol/capability_night.go` 的 `nightSignalValid`、`internal/agentpaper/night_signal_evidence.go`）；停損 384 點與 04:50 出場對過 `tools/ops/lib/daily_release.py` 裡寫死的值，設定檔和名單、凍結的策略版本與訊號設定對得上，都有測試釘住。一組測試用真的訊號程式（`backtest signal` 的 `main`）與真的擷取指令（`market session-evidence` 的 `main`，只有永豐那一端換成合成的分鐘 K 棒）配合成的 TMF 日線，走過：日盤大跌 2% 當晚做多、大漲 2% 放空、沒到門檻、市場狀態不合格、離最後交易日太近、結算日用次月；演練模式抓的檔與抓失敗留下的檔不會被拿來用；檔在訊號程式執行中被換掉、檔被改過、檔不在受治理的目錄，各記各的原因。另一個測試真的起子行程。把外掛、交易時段的算法、引擎的停損與有盤時段、共用的訊號呼叫、可進場狀態的讀法與設定檔一處一處改壞 152 處，151 處有測試失敗（第一輪 148 處有 5 處沒被抓到：3 處補了測試，1 處是排序用的資料裡多餘的一項、拿掉了，重跑都抓到；再加 4 處新補的路徑也都抓到；剩 1 處改了不影響行為：訊號綁的近月已經確認就是當晚的近月，回傳哪一個都一樣）。舊 Paper 15:00 寫的檔在 bot 的容器裡讀不讀得到、訊號程式帶著它跑多久、夜盤的報價與當盤極值、04:50 的出場，都是 `not_observed`。
- 容器的參數在 session 內用真的 Docker 跑過（替身映像：`python:3.14-slim` 加上這個 repo 的 `tools`、`strategies`、`rules`，不是正式的 Runtime 映像）：設定檢查對得上、bot 跑得起來並把帳本寫進主機資料夾、其他地方都寫不進去、看不到 Paper 的 `realtime`、STOP 與 `docker stop` 都有效。
- 行情服務也在 session 內實際跑過一次：真的 `market serve` 行程、真的 Shioaji SDK 1.7.7（只載入，Context 沒有連線數所以不登入）、真的 Unix socket；bot 容器經唯讀掛載的 socket 目錄問到服務，09:01 與 09:02 記 `opening_window_unavailable:market_login_not_approved`、09:03 記當天不進場，帳本以 10001 寫進主機資料夾；SIGTERM 後服務收掉 socket，沒有留下登入次數檔。
- 測試強度：把 `internal/papercontrol/bots.go` 與指令分派一處一處改壞 94 處、把 `tools/market/lib/service.py` 與 `market serve` 改壞 108 處，每一處都要有測試失敗；行情服務原本有 12 處沒被抓到，補測試後都抓到，剩 1 處改了不影響行為（磁碟上的負數次數本來就不會低於本行程自己數的）。
- 沒走過的層：行情服務真的登入永豐讀報價、正式 Runtime 映像裡的 bot、容器裡真的跑 `backtest signal`、journald 的 log、主機常駐與重開機，都是 `not_observed`，裝上主機後的第一個交易日補。
