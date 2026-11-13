# Bot CLI

一個策略一個 bot 的 dry run。每個 bot 只跑一個策略、自己一本帳、在本機用真實行情模擬成交。
決定書：`workspace/decisions/2026-11-13-one-bot-per-strategy-dry-run.md`。

在 Repository 根目錄以 `.\bot.cmd` 呼叫；以下省略 Windows 啟動器前綴。

```text
bot tick --config <strategies/bots/*.yaml> --state-dir <dir> [--now <ISO 時間>] [--dry-run]
bot run --config <strategies/bots/*.yaml> --state-dir <dir> [--max-ticks <n>]
bot status --state-dir <dir>
bot summary --state-root <dir>
```

## 邊界

- bot 沒有送單、查帳、取消或 Live 能力；設定檔的 `mode` 只接受 `simulation`，其他值以 `bot_mode_unsupported` 拒絕。實單要經過下單閘門（Risk 加 Broker Tool），那一層另提方案。
- 行情只經 Host Broker gateway 的唯讀 Market 命令（`contracts`、`quote`、`opening-window`）；bot 不讀金鑰、不直接呼叫 Shioaji。
- 訊號由回測同一份 Signal Runtime（`backtest signal`）依凍結設定算出，bot 不另寫一份規則。
- 每個策略固定 1 口，停損點數換算的損失不得超過 `maximum_planned_loss_twd`。

## 命令

- `tick`：跑一次判斷。持有中先看停損，再問策略要不要出場；空手且到了策略的進場那一分鐘才判斷進場，一天只判斷一次，晚了不補單。`--dry-run` 只回報會記什麼（`would_record`），不寫帳本。
- `run`：常駐，每分鐘第 5 秒跑一次 `tick`。單次出錯只記一筆 `error`，下一分鐘照常跑。
- `status`：一個 bot 的筆數、損益、持倉、最近五次判斷。
- `summary`：資料夾下所有 bot 的總表。`total_pnl_twd_sum_of_bots` 是各 bot 相加，不是同一個期貨帳戶的損益（真帳戶多空會互抵）。

## 行為

- 行情讀不到：空手時當天記一筆有原因的「不做」；持有中記一筆 `skip`，下一分鐘再試，恢復後用當下的價處理停損與出場。沒有自動鎖。
- 唯一的鎖：在 `--state-dir` 放一個名為 `STOP` 的檔。有它就不進新場；已經持有的照常停損與出場。
- 模擬成交：買進用賣價（沒有或比成交價有利時用成交價）加 `slippage_points`，賣出用買價減 `slippage_points`，另扣每口單邊 `fee_twd_per_side`。
- 沒有那一年的官方休市表時當天記 `calendar_unknown`，不進場。

## 輸出與 Exit Code

stdout 最後一行是 JSON envelope：`schema_version`、`tool`、`command`、`run_id`、`timestamp`、`status`、`data`、`error`。`data` 一律帶
`simulated: true`、`broker_order_created: false`、`account_queries: false`、`order_effect: none`、`live_effect: none`。

| Exit | 意思 |
| --- | --- |
| 0 | 成功（包含「今天不做」與「這一分鐘讀不到行情」） |
| 2 | 設定檔或參數無效（`bot_config_*`、`bot_mode_unsupported`、`bot_plugin_unknown`、`now_invalid`） |

## 副作用

只寫 `--state-dir/book.sqlite`（只能新增，UPDATE 與 DELETE 由 trigger 拒絕）。經 gateway 讀行情時，Market Tool 會在 realtime 目錄寫 `bot-*.json`。
不存秘密、帳號或券商憑證。

## 加一個策略

1. 在 `tools/bot/lib/strategies/` 加一個檔，實作 `entry_due`、`decide_entry`、`exit_reason` 三個方法，並在 `load_strategy` 登記。
2. 在 `strategies/bots/` 加一個設定檔。
3. 開一個新的 bot；其他 bot 不用動。
