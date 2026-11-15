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
| 1b | bot 上主機：唯讀行情服務（`market serve`）、主機的開、關、查 bot 三個動作、指令單範本 | 程式已寫好；還沒裝上主機（要一次收盤後的 `upgrade-paired` 與指令單更新） |
| 2 | 其餘 6 個策略的外掛與設定檔；總表進 Dashboard；LINE 通知改接 bot | S3 的外掛（`daily_open`）與設定檔已寫好，還沒上主機；其餘 5 個策略、Dashboard、LINE 未做 |
| 3 | 新舊並行 5 個交易日；之後問 Owner 要不要關現行 Paper，並清掉不再用的程式 | 未做 |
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
| 類股相對強弱 | 08:47 進、13:43 出，多空都做 | 訊號走 `backtest signal`，可以沿用 `daily_open`，還缺三件：凍結規則（0.1.2）要求當天的 Market Agent 把 TMF 判成 Sideway 才進場，bot 沒有 AI，怎麼處理要 Owner 決定；開盤跳空 10% 以內的檢查；類股報酬指數資料（並行期間讀舊 Paper 同步的那一份） |
| T1 通道突破、B1 期現價差 | 08:47 進、持有多日 | 引擎要先會持有多日：持有天數、夜盤也看停損、到期前的安全日；B1 另需前一日 14:00 的 basis 擷取（現在由舊 Paper 的排程抓） |
| E1 月初做多 | 月底 08:47 進、持有 4 個交易日 | 同樣要多日持有；月底判斷現在寫在 Go（`portfolio_multi_day.go`），要搬成外掛 |
| 夜盤價格衝擊 | 15:00 進、隔天 05:00 出 | 要夜盤的交易日歸屬、夜盤的報價與停損、13:45 後的日盤開高低收；凍結規則（0.2.0）要求 Regime 是 Bull 而且信心至少 0.70，舊 Paper 用的是 Market Agent 當天的判斷，和類股相對強弱是同一個待決定的問題 |

## 驗證

- 1a：`python -B -m unittest tools/bot/tests/test_bot.py`、`python -B -m unittest discover -s tests/harness`、`go test ./tests/repositoryhygiene/...`。
- 1b：`python -B -m unittest tools.bot.tests.test_bot tools.market.tests.test_service tools.market.tests.test_serve_command tests.cloud.test_market_service_launcher tests.cloud.test_deployment_contract tests.cloud.test_agent_deploy tests.cloud.test_release_scope`、`go test ./internal/papercontrol/... ./cmd/...`。
- 2（S3）：`python -B -m unittest tools.bot.tests.test_bot`。其中一組測試用真的訊號程式（`backtest signal` 的 `main`）配合成的 TX、TMF 日線，確認外掛送的參數它收、它回的答案外掛看得懂；另一個測試真的起子行程。把外掛、訊號呼叫、設定檢查與 S3 設定檔一處一處改壞 89 處，每一處都有測試失敗（第一輪 83 處有 4 處沒被抓到，補測試後重跑那 4 處，再加 6 處新補的路徑，都抓到）。
- 容器的參數在 session 內用真的 Docker 跑過（替身映像：`python:3.14-slim` 加上這個 repo 的 `tools`、`strategies`、`rules`，不是正式的 Runtime 映像）：設定檢查對得上、bot 跑得起來並把帳本寫進主機資料夾、其他地方都寫不進去、看不到 Paper 的 `realtime`、STOP 與 `docker stop` 都有效。
- 行情服務也在 session 內實際跑過一次：真的 `market serve` 行程、真的 Shioaji SDK 1.7.7（只載入，Context 沒有連線數所以不登入）、真的 Unix socket；bot 容器經唯讀掛載的 socket 目錄問到服務，09:01 與 09:02 記 `opening_window_unavailable:market_login_not_approved`、09:03 記當天不進場，帳本以 10001 寫進主機資料夾；SIGTERM 後服務收掉 socket，沒有留下登入次數檔。
- 測試強度：把 `internal/papercontrol/bots.go` 與指令分派一處一處改壞 94 處、把 `tools/market/lib/service.py` 與 `market serve` 改壞 108 處，每一處都要有測試失敗；行情服務原本有 12 處沒被抓到，補測試後都抓到，剩 1 處改了不影響行為（磁碟上的負數次數本來就不會低於本行程自己數的）。
- 沒走過的層：行情服務真的登入永豐讀報價、正式 Runtime 映像裡的 bot、容器裡真的跑 `backtest signal`、journald 的 log、主機常駐與重開機，都是 `not_observed`，裝上主機後的第一個交易日補。
