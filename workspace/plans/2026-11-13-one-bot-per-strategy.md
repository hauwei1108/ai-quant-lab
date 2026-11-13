# 一個策略一個 bot：dry run 改法

目標：台指期每個策略各自一個 bot 做 dry run（本機模擬成交、各自記帳、互不影響），Owner 可以用「加一個設定檔、開一個 bot」加策略；完成條件是 7 個策略各有一個 bot 在主機上連續跑滿 5 個交易日、每天都有判斷紀錄，而且沒有任何一個 bot 的問題停掉其他 bot。

決定書：`workspace/decisions/2026-11-13-one-bot-per-strategy-dry-run.md`。給 Owner 看的方案文件：https://claude.ai/artifact/DCcUD7RDWaLpr3Tfs2Zw3W 。

## 三層

1. 策略外掛（`tools/bot/lib/strategies/`）：只回答進場與出場，不知道別的策略。訊號沿用 `backtest signal`。
2. 模擬或實單的開關（設定檔 `mode`）：現在只有 `simulation`。
3. 下單閘門（Risk 加 Broker Tool）：只在實單用，還沒做；現行 `internal/paperrisk`、`tools/broker`、Host Broker gateway 留給它。

## 階段

| 階段 | 內容 | 狀態 |
| --- | --- | --- |
| 1a | bot 骨架（設定、帳本、模擬成交、停損、STOP 檔、CLI）＋ D1 外掛＋測試 | 本 PR |
| 1b | bot 上主機：常駐服務、和 gateway 的權限、每日資料同步的依賴、主機指令單 | 未做 |
| 2 | 其餘 6 個策略的外掛與設定檔；總表進 Dashboard；LINE 通知改接 bot | 未做 |
| 3 | 新舊並行 5 個交易日；之後問 Owner 要不要關現行 Paper，並清掉不再用的程式 | 未做 |
| 4 | 下單閘門與 Live 前的下單路徑驗收（另提方案） | 未做 |

## 1b 要先查清楚的事

- bot 在主機上用哪個執行環境：`backtest signal` 需要 Paper 映像裡的 Python 套件，主機 gateway 的 venv 是否足夠是 `UNKNOWN`。候選做法是用同一個映像另開容器跑 bot（掛 gateway 的 socket、行情資料夾與 bot 自己的資料夾）。
- D1 的訊號要讀 TX 日線，現在由現行 Paper 盤前的 `market data ensure` 同步。並行期間 bot 依賴它；關掉現行 Paper 之前 bot 要有自己的同步。
- gateway 是單執行緒，7 個 bot 每分鐘各讀一次報價會排隊；持有中的 bot 才需要每分鐘讀，空手的 bot 只在自己的進場時間讀。上線後量一次實際耗時。
- gateway 的 `--context` 與 `--output` 路徑限制：bot 用現有的唯讀行情 Context，輸出檔名以 `bot-` 開頭，不和現行 Paper 的檔相撞。
- D1 的 `market opening-window` 在 11/12、11/13 都以 `internal_error` 失敗（PR #284 加了紀錄，11/16 看原因）。bot 用同一個命令，這個 bug 不修，D1 的 bot 也會每天記「讀不到開盤區間」。

## 其餘策略的外掛（階段 2 的估計難度）

| 策略 | 進出場 | 備註 |
| --- | --- | --- |
| S3 連跌三天做多、類股相對強弱 | 08:47 進、13:43 出 | 訊號走 `backtest signal`，和 D1 幾乎同型 |
| T1 通道突破、B1 期現價差 | 08:47 進、持有多日 | 要加「持有天數」與換月前出場；B1 另需前一日 14:00 的 basis 擷取 |
| E1 月初做多 | 月底 08:47 進、持有多日 | 月底判斷現在寫在 Go（`portfolio_multi_day.go`），要搬成外掛 |
| 夜盤價格衝擊 | 15:00 進、夜盤出 | 要夜盤的交易日歸屬與 session evidence |

## 驗證

- 1a：`python -B -m unittest tools/bot/tests/test_bot.py`、`python -B -m unittest discover -s tests/harness`、`go test ./tests/repositoryhygiene/...`。
- 沒走過的層：真實 gateway 讀行情、真實 `backtest signal`、主機常駐，都是 `not_observed`，1b 上主機後補。
