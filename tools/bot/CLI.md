# Bot CLI

一個策略一個 bot 的 dry run。每個 bot 只跑一個策略、自己一本帳、在本機用真實行情模擬成交。
決定書：`workspace/decisions/2026-11-13-one-bot-per-strategy-dry-run.md`、`workspace/decisions/2026-11-13-bot-host-actions-and-market-service.md`。

在 Repository 根目錄以 `.\bot.cmd` 呼叫；以下省略 Windows 啟動器前綴。

```text
bot tick --config <strategies/bots/*.yaml> --state-dir <dir> [--now <ISO 時間>] [--dry-run]
bot run --config <strategies/bots/*.yaml> --state-dir <dir> [--max-ticks <n>]
bot status --state-dir <dir>
bot summary --state-root <dir>
```

## 邊界

- bot 沒有送單、查帳、取消或 Live 能力；設定檔的 `mode` 只接受 `simulation`，其他值以 `bot_mode_unsupported` 拒絕。實單要經過下單閘門（Risk 加 Broker Tool），那一層另提方案。
- 行情只向主機上的行情服務（`market serve`，見 `tools/market/CLI.md`「行情服務」）要：某商品某交割月份現在的報價，以及當天的開盤區間。bot 不讀金鑰、不登入永豐、不呼叫 Shioaji，也不連 Host Broker gateway（那條通道上有下單命令）。socket 預設 `/run/aiql-market/market.sock`，可用環境變數 `AIQL_BOT_MARKET_SOCKET` 指到別處。
- 訊號由回測同一份 Signal Runtime（`backtest signal`）依凍結設定算出，bot 不另寫一份規則。
- 要看市場狀態（Regime）的策略，bot 用登錄的 `market summary` 與 `market indicators` 兩個指令算：只讀本機已經同步好的 TX 日線，不連線、不經過行情服務。門檻來自 `rules/market-regime/tmf-daily-3.0.0.yaml`，哪些狀態可以進場來自凍結的策略版本，bot 不另寫一份。夜盤價格衝擊不走這一條：它的市場狀態是訊號程式自己算的，bot 只核對答案（見該節）。
- 每個策略固定 1 口，停損點數換算的損失不得超過 `maximum_planned_loss_twd`。

## 命令

- `tick`：跑一次判斷。持有中先看停損，再問策略要不要出場；空手時只在策略的進場時段內判斷進場。一個 bot 同時最多一筆部位。`--dry-run` 只回報會記什麼（`would_record`），不寫帳本。`--now` 是重播：整個 tick（包含「判斷做完時幾點」）都用那個時間。
- `run`：常駐，每分鐘第 5 秒跑一次 `tick`，每次寫一筆心跳（`heartbeat.json`）。單次出錯只記一筆 `error`，下一分鐘照常跑。收到 SIGTERM 時做完手上的 tick 就結束（`stopped_by_signal: true`）。有事發生的 tick 先各印一行 JSON，最後一行才是結果 envelope。
- `status`：一個 bot 的筆數、損益、持倉（含停損價）、最近五次判斷、最近一次讀不到行情的時間與原因（`last_skip`）、最近一次 tick 出錯的時間與例外種類（`last_error`；那一分鐘沒有看停損）、最近一筆出場（`last_exit`：出場時間與原因、`stop_seen_by`、進場時間、進場價、停損價、成交價、點數、損益，以及出場那一刻報價的成交價、買賣價、當盤高低與報價時間）、最近一筆停損出場（`last_stop_exit`，欄位同 `last_exit`；之後又有別筆出場也看得到停損那筆），以及常駐行程是否還活著（`running`：最近 180 秒內有心跳；`last_tick_at`、`last_tick`）。
- `summary`：資料夾下所有 bot 的總表。`total_pnl_twd_sum_of_bots` 是各 bot 相加，不是同一個期貨帳戶的損益（真帳戶多空會互抵）。

## 行為

- 進場時段：策略給一個時段 `[開始, 結束)`。時段前不問行情；時段內行情暫時讀不到就記一筆 `skip`，下一分鐘再試；判斷與報價做完時已經超過時段，或時段過了還沒有結論，就記下當天沒進場與原因（`outside_entry_minute`，或時段內最後一次讀不到行情的原因），不補單。一天只會有一個結論。
- 持有中行情讀不到：記一筆 `skip`（同一個原因連續發生只記第一筆），下一分鐘再試，恢復後用當下的價處理停損與出場。沒有自動鎖。
- 唯一的鎖：在 `--state-dir` 放一個名為 `STOP` 的檔。有它就不進新場；已經持有的照常停損與出場。主機上怎麼放見 `docs/operations/paper-host.md`「策略 bot」。
- 模擬成交：買進用賣價（沒有或比成交價有利時用成交價）加 `slippage_points`，賣出用買價減 `slippage_points`，另扣每口單邊 `fee_twd_per_side`。
- 停損每分鐘看一次，兩個條件任一成立就算觸及：現在的成交價已經越過停損價；或進場那一天的盤（到進場後第一個清晨 05:00 夜盤收盤為止；夜盤跨過午夜仍是同一盤）創了比進場那一刻更高（做多是更低）的新極值而且越過停損價（兩次 tick 之間碰到又回來的也算）。成交價不會比停損價好：價格還在停損價之外就用當下的價，已經回來就用停損價，都再讓 `slippage_points`。出場事件的 `stop_seen_by` 記是哪個條件看到的。停損先於策略的時間出場。
- 換月照官方休市表：月結算日是當月第三個週三，休市就順延到下一個交易日；結算日當天起近月就是下一個月份。持有中報價的契約和進場時不同就不使用那個報價。
- 沒有那一年的官方休市表時當天記 `calendar_unknown`，不進場；近月的結算日查不到時記 `expiry_unverified`，不進場。
- 策略的出場時間 bot 沒醒著：醒來第一個讀得到行情的 tick 就出場；日內策略已經跨日、夜盤策略已經過了隔天清晨 05:00 收盤，記 `late_exit`。
- 會留倉的策略（`multi_day`）持有中的每個交易日，進場時段一到就記一筆沒進場的判斷，原因是 `position_held`，當天不再判斷進場，就算稍後停損出場也一樣。進場時段開始之前就已經出場的那一天照常判斷。週末與休市日不記。
- 留倉時停損日盤夜盤都看；進場後第一個清晨 05:00 夜盤收盤之後只看每分鐘的成交價（之後的當盤極值和進場那一刻的不能比），開盤就跳空越過停損價時用當下的價出場。
- 持有中只在交易所有盤的時段問行情：交易日的日盤（08:45 至 13:45）與那一天開的夜盤（15:00 至隔天 05:00）。其他時間（兩盤之間、清晨收盤後、週末與休市日）的 tick 回 `holding`、原因 `market_closed`：不問行情、不寫帳本，也不會有模擬成交，行情服務在這些時段可以登出。出場時間落在沒有盤的時候（持有天數滿了但 bot 沒醒著、日內策略隔天才醒來），等下一個有盤的時段第一個讀得到行情的 tick 出場。那一天的休市表查不到時照常問。空手時不受這一條影響，照策略的進場時段。

## D1（`opening_weakness`）和研究、舊 Paper 的差別

- 進場價：研究用 09:01 那根分鐘棒的開盤價；bot 用判斷當下的買價再讓滑價，判斷在 09:01:05 之後。
- 進場期限：凍結規則是 09:01 那一分鐘；`entry_grace_seconds: 120` 是判斷與報價的處理時間（到 09:03:00 前），和舊 Paper Runtime 的寬限相同。
- Regime：凍結規則寫明 Regime 只記錄、不擋進場；bot 不看 Regime。舊 Paper 的 Regime 從 2026-10-29 起是 Runtime 用前一個交易日的 TX 日線照固定門檻算的（`rules/market-regime/tmf-daily-3.0.0.yaml`），不是 AI 判斷；D1 三個方向都收，所以舊 Paper 只在算不出來的日子不進場。
- 停損：研究用分鐘棒最高價判斷、以停損價成交；bot 一分鐘看一次，用成交價與當盤最高判斷，成交價同上。
- 每日資料：訊號程式讀 TX 日線。bot 自己不同步資料，資料夾由啟動它的那一層掛進來（主機上是舊 Paper 的行情資料夾，唯讀）。主機上這個資料夾有兩邊在更新：舊 Paper 盤前自己的同步，以及主機的資料工作（`docs/operations/paper-host.md`「bot 自己抓資料」），後者不靠舊 Paper。

## S3（`daily_open`）和研究、舊 Paper 的差別

`daily_open` 是「盤前就有訊號、開盤後進場、當天出場」這一型的外掛；S3 連跌三天做多（`strategies/bots/s3-three-down-days.yaml`）是第一個用它的。

- 訊號：`backtest signal` 只讀前一個交易日以前收完的 TX 與 TMF 日線。這一型不用開盤區間，判斷時不向行情服務要任何東西，進場才要報價。
- 進場條件：設定檔的 `entry_signals` 寫明哪個方向、哪個訊號原因才進場（S3 是 `long: three_lower_tx_closes`）。訊號程式回空手時照記它自己的原因，例如 `signal_not_triggered`（規則沒觸發）、`previous_completed_session_missing`（前一個交易日的日線還沒到）、`execution_contract_or_expiry_ineligible`（離最後交易日 3 個交易日以內）。其他答案一律記 `signal_invalid`，不進場。
- 契約：訊號程式選的是前一個交易日成交量最大的 TMF 契約。bot 另外要求它就是當天的近月，不是就記 `signal_contract_not_front_month`、不進場。成交量在結算日之前就換到次月的日子會這樣；研究在這種日子可能有交易。
- 進場價：研究用 08:47 那一分鐘（標 08:48 的分鐘棒）的開盤價；bot 用判斷當下的賣價再加滑價，判斷在 08:47:05 之後。
- 進場期限：凍結規則是 08:47；`entry_grace_seconds: 120` 是判斷與報價的處理時間（到 08:49:00 前）。舊 Paper 的 08:47 進場步驟期限是 10 分鐘。
- 出場價：研究用標 13:42 那根分鐘棒的收盤價；bot 在 13:43 起第一個讀得到行情的 tick 出場，用買價再讓滑價。
- 停損：和 D1 同一套，做多看成交價與當盤最低。
- Regime：凍結規則沒有 Regime 門檻，bot 不看 Regime。舊 Paper 進場時要有 Runtime 算出來的 Regime（和 D1 那一項相同），算不出來就不進場。
- 帳戶層：舊 Paper 在日盤口數已滿、有未完成的委託或同契約有別的策略放空時不進場；bot 各記各的帳，沒有這些限制。
- 每日資料：和 D1 一樣，日線由啟動 bot 的那一層掛進來，bot 自己不同步。

## 類股相對強弱（`daily_open`）和研究、舊 Paper 的差別

設定檔 `strategies/bots/sector-relative-strength.yaml`。和 S3 同一個外掛，另外在設定檔打開三關：`previous_session_field`（訊號要是前一個交易日的）、`regime_gate`（市場狀態）、`opening_gap_guard`（開盤跳空）。多空都做。判斷的順序是訊號、契約、訊號日期、市場狀態、開盤跳空；前一關沒過就不問後面的，所以訊號空手的日子不算市場狀態、也不要報價。

- 訊號：`backtest signal` 讀前一個交易日以前收完的 TMF、TX 日線與證交所電子、金融兩個類股的報酬指數。前一個交易日電子減金融的報酬，落在它之前 252 個交易日的最低兩成就做多、最高兩成就放空，兩個方向的原因都是 `sector_relative_extreme_with_prior_sideway_regime`。空手時照記訊號程式自己的原因，例如 `sector_relative_not_extreme`（不在兩端）、`sector_reference_not_ready`（類股資料還沒有那一天的）、`prior_tx_regime_not_applicable`（它自己的條件不成立，見「市場狀態」那一項）、`tmf_contract_unsafe`（離最後交易日 3 個交易日以內）、`tmf_signal_stale`（最後一筆 TMF 日線離當天超過 4 天）。類股資料整份讀不到時訊號程式回錯誤，記 `signal_failed:` 加它的錯誤碼。
- 訊號日期：訊號程式把當天以前最後一筆 TMF 日線那一天當訊號日，只擋隔超過 4 天的；前一個交易日的資料還沒同步到時，它會拿更早一天的資料回答。bot 要求答案裡的 `sector_signal_date` 就是行事曆上的前一個交易日，不是就記 `signal_not_from_previous_session`、不進場；前一個交易日查不到（年初而沒有前一年的休市表）記 `calendar_unknown`。研究的資料是齊的，沒有這個情況；舊 Paper 的程式沒有檢查這個欄位。
- 契約：和 S3 一樣，訊號程式選前一個交易日成交量最大的 TMF 契約，bot 另外要求它是當天的近月（`signal_contract_not_front_month`）。這個訊號把「哪一天、哪個契約」綁在 `opening_gap_guard` 裡；綁的不是當天、不是它選的契約，或裡面的收盤與上限不合理，記 `signal_invalid`。
- 市場狀態：前一個交易日收盤的 TX 狀態，照 `rules/market-regime/tmf-daily-3.0.0.yaml` 用 `market summary --product TX --session day` 與 `market indicators --product TX` 算，和舊 Paper 是同一份規格、同一組數字（舊 Paper 自 2026-10-29 起也是程式算的）。收盤高於 120 日均線且 60 日報酬不低於 5% 是 Bull，低於均線且報酬不高於 -5% 是 Bear，其餘 Sideway；20 日波動不高於它過去 252 個值的 30 百分位是 Low，不低於 70 百分位是 High，其餘 Normal。哪些狀態可以進場照凍結的策略版本（`strategies/library/<策略>/<版本>.yaml` 的 `regime_eligibility`，判斷的順序和 `strategy evaluate` 相同）：這個策略只收 Sideway 配 Low 或 Normal，多空都可以；不合格記 `market_regime_not_applicable`。凍結的版本如果限制方向或要求更高的信心，原因是 `position_not_allowed_in_market_regime`、`market_regime_confidence_below_minimum`。
- 市場狀態算不出來就不進場，原因是 `regime_unavailable:` 加上卡在哪裡：`summary_failed`、`indicators_failed`（指令失敗或 25 秒內沒答）、`source_date_invalid`（最後一個收完的 TX 日盤不是前一個交易日，或離當天超過 4 天）、`evidence_incomplete`（數字缺或不合理）、`evidence_mismatch`（兩個指令讀到的不是同一批資料檔）、`calendar_unknown`。長假之後的第一個交易日前一個交易日都在 5 天以前（2026 年是 2/23、4/7、9/29、10/27），一定是 `source_date_invalid`，舊 Paper 也一樣。
- 研究沒有 bot 這一關：回測只有訊號程式自己的條件，看的是訊號日再前一個交易日的 TX 狀態（研究用的規格 `rules/market-regime/tx-daily-1.0.0.yaml`）。所以前一個交易日自己大漲或大跌的日子，回測可能有交易，bot 與舊 Paper 沒有。舊 Paper 每天盤前都算市場狀態；bot 只在訊號是做多或放空的日子算，訊號空手的日子判斷紀錄裡沒有市場狀態。
- 開盤跳空：訊號程式給前一個交易日的 TMF 收盤與上限（10%）。開盤價順著進場方向（做多看往上、放空看往下）跳空超過上限記 `opening_gap_exceeded`、不進場；剛好等於上限可以進場。舊 Paper 用 08:46 那一分鐘 K 棒的開盤價，研究用日線的開盤價；bot 用行情服務報價裡當盤的開盤價（`open`），不另外抓 K 棒。報價裡沒有開盤價記 `opening_price_unavailable`，下一分鐘再試，到 08:49 還沒有就當天空手。期交所的漲跌幅限制本來就是前一日結算價的上下 10%（`rules/product-specs/tmf-1.0.0.json`），這一關平常擋不到。
- 進場價與期限：凍結規則是 08:46 那一分鐘的開盤觀察完成之後進場，舊 Paper 與 bot 都在 08:47 判斷；研究用當天日盤的開盤價。bot 做多用判斷當下的賣價加滑價、放空用買價減滑價。`entry_grace_seconds: 120`（到 08:49:00 前）要容得下訊號程式（最多 50 秒）與兩個行情指令（各最多 25 秒）。
- 出場價與停損：凍結規則 13:43 出場、停損 380 點。研究用標 13:42 那根分鐘棒的收盤價，停損從日盤開盤價起算；bot 在 13:43 起第一個讀得到行情的 tick 出場，停損從自己的成交價起算，放空看成交價與當盤最高。
- 帳戶層：和 S3 那一項相同，bot 各記各的帳。
- 每日資料：TMF、TX 日線與類股報酬指數（`workspace/data/market/twse/TwseSectorTotalReturn/`）都在主機的行情資料夾裡，由啟動 bot 的那一層掛進來，bot 自己不同步；主機上由舊 Paper 盤前的同步與資料工作各自更新（見 D1 那一項）。
- 重播：`tick --now` 重播過去某一天時，訊號程式照那一天算，但 `market summary` 看的是電腦上真正的現在。資料裡已經有那一天或更晚的日線時，市場狀態是 `regime_unavailable:source_date_invalid`，重播不出當天的進場。

## T1、B1、E1（`multi_day`）和研究、舊 Paper 的差別

`multi_day` 是「日盤開盤後進場、抱幾個交易日」這一型的外掛。三個設定檔：T1 通道突破（`t1-channel-breakout.yaml`）、B1 期現價差（`b1-basis-deviation.yaml`）、E1 月初做多（`e1-turn-of-month.yaml`）。

- 進場條件（`entry_rule`）：`signal` 是 `backtest signal` 回設定檔 `entry_signals` 寫明的方向與原因（T1、B1 都是 `long: signal_long`），訊號只讀前一個交易日以前收完的資料；`month_end` 是當天為當月最後一個交易日（E1，方向寫在 `side`），只看交易所行事曆，不執行訊號程式。訊號程式回空手時照記它自己的原因（T1 `no_breakout`、B1 `deviation_not_extreme`，或資料沒到的 `previous_completed_session_missing`、`basis_input_missing`、`lookback_history_insufficient`），連同它算出來的數字一起記在判斷紀錄裡。E1 不是月底記 `not_last_trading_date_of_month`；跨年而沒有下一年的休市表時記 `month_end_unverified`。
- 契約、到期、持有天數：照行事曆算，和舊 Paper 同一套規則（`cmd/quant-cloud-runtime/portfolio_multi_day.go`）。契約是當天的近月，不換月。`expiry_rule: window_after_holding`（B1、E1）要求抱完 `holding_trading_days` 之後離契約最後交易日還有 `minimum_trading_days_to_expiry` 個交易日，不夠就記 `expiry_too_close`、不進場；`clip_holding`（T1）在離最後交易日只剩這麼多個交易日以內不進場，持有天數最多抱到還剩這麼多天的那個交易日。到期日查不到記 `expiry_unverified`。這些都在問訊號之前判斷。
- B1 的契約：`contract_check: basis_front_month` 要求訊號程式算價差用的 TX 月份就是當天的近月，不是就記 `basis_contract_mismatch`、不進場。研究與舊 Paper 也是這一條。
- 出場：進場日算第 1 個交易日，第 N 個交易日的 `exit_time`（15:00，夜盤開盤）起第一個讀得到行情的 tick 出場，原因 `holding_limit_reached`，用買價再讓滑價。舊 Paper 是每個日盤收盤把持有天數加一、滿了在下一次有行情時出場，是同一個時間；研究用那個交易日的日盤收盤價。持有天數每次都從進場日照行事曆重算，bot 中途停過也一樣；算不出來（休市表讀不到，或部位的契約不是進場日的近月）就記 `holding_clock_unverified` 出場。
- 進場價與期限：凍結規則是日盤開盤進場，舊 Paper 與 bot 都在 08:47 判斷；研究用當天日盤的開盤價，bot 用判斷當下的賣價再加滑價。`entry_grace_seconds: 120` 和其他 bot 相同。
- 停損：凍結規則是日盤夜盤每 60 秒看一次，bot 每分鐘看一次成交價（進場當天的日盤與當晚的夜盤、到隔天清晨 05:00 收盤前，另看當盤新低）。研究只看得到日盤，夜盤碰到停損又回來的那種，研究裡不會出場。
- 再進場：凍結規則只禁止持有中再進場。bot 在進場時段開始時空手就照常判斷，所以夜盤出場（停損，或持有天數滿了）之後的那個早上有訊號會再進場。研究在持有天數滿了的隔天也會再進場，但夜盤的停損它算在隔天日盤，那一天不會再進場。舊 Paper 在夜盤出場之後的那個交易日一律不再進場，因為那一天的委託編號已經用過。
- Regime：凍結規則寫明 Regime 只記錄、不擋進場，bot 不看。舊 Paper 進場時要有 Runtime 算出來的 Regime（和 D1 那一項相同）。
- 帳戶層：舊 Paper 有多日策略合計口數、未完成委託等限制；bot 各記各的帳，沒有這些限制。
- 每日資料：T1 讀 TX 與 TMF 日線。B1 另外要 TX 分鐘線、加權指數收盤，以及主機每天收盤後擷取的 `workspace/data/market/session-evidence/tx-basis-<日期>.json`（舊 Paper 14:00 抓；它沒抓到時，主機的資料工作 14:20 起向行情服務要來寫）；這些都由啟動 bot 的那一層掛進來（主機上是舊 Paper 的行情資料夾，唯讀；日線與加權指數收盤的更新見 D1 那一項）。E1 不讀行情資料。

## 夜盤價格衝擊（`night_session`）和研究、舊 Paper 的差別

`night_session` 是「日盤收盤後才有訊號、當晚夜盤進場、隔天清晨夜盤收盤前出場」這一型的外掛；夜盤價格衝擊（`strategies/bots/night-price-shock.yaml`）是第一個用它的。多空都做：日盤大跌當晚做多，大漲當晚放空。

- 訊號：`backtest signal` 加上 `--session-evidence <檔>`。它讀前一個交易日以前收完的 TMF 日線，加上當天完整日盤的近月與次月分鐘 K 棒（下一項的證據檔）。當天近月的日盤報酬（收盤除以開盤減一）絕對值達到它之前 126 個合格交易日的 85 百分位、當天的真實波幅不小於前 20 日的平均、市場狀態合格，而且離近月最後交易日超過 2 個交易日，才有方向：報酬為負做多（`negative_shock_intraday_long_next_session`），為正放空（`positive_shock_intraday_short_next_session`）。空手時照記訊號程式自己的原因：`shock_below_threshold_cash`（沒到門檻，平常都是這個）、`regime_cash`（市場狀態不合格）、`signal_contract_ineligible_cash`（離最後交易日 2 個交易日以內）、`true_range_filter_cash`、`reference_warmup_cash`、`signal_ohlc_incomplete_cash`、`zero_return_cash`。訊號程式算出來的日盤報酬、門檻、波幅比與市場狀態一起記在判斷紀錄裡。
- 日盤 K 棒證據檔：bot 不自己向永豐抓。舊 Paper 每天 15:00 夜盤開盤那一步用 `market session-evidence` 抓當天日盤近月與次月的分鐘 K 棒，寫成行情資料夾的 `session-evidence/tmf-<日期>-<release>.json`；bot 經唯讀掛載讀同一份，和 B1 讀 14:00 的期現價差檔是同一種做法。主機的資料工作另外在收盤後（14:02 起）向行情服務要同一份資料，寫成同一個資料夾的 `tmf-<日期>-bot-data.json`（`docs/operations/paper-host.md`「bot 自己抓資料」），不靠舊 Paper。bot 只用檔名是當天日期、不是連結的一般檔，同一天有好幾份時用最新寫的那一份；內容要是完整的 JSON 而且 `historical_rehearsal` 是 `false`，所以換版演練留下的檔、抓失敗時留在原位的錯誤回報、還沒寫完的檔都不用。檔的內容（契約、每一分鐘、雜湊與彙總）由訊號程式自己驗，它也只收這個目錄裡的檔。bot 記下它看到的那一份的檔名與 SHA-256；訊號程式回報它讀的那一份雜湊不同，就是中間被舊 Paper 換掉重抓，記 `session_evidence_changed`，下一分鐘再問。
- 沒有檔的日子：進場時段內每分鐘看一次。還沒有檔記 `session_evidence_unavailable`，有檔但沒有一份能用記 `session_evidence_not_ready`；訊號程式回「檔還沒寫完或剛被換掉」的那幾種錯誤（`signal_failed:operational_session_evidence_` 加 `missing`、`invalid`、`incomplete`、`hash_mismatch`、`aggregate_mismatch`）也是下一分鐘再問。到 15:10 還沒有結論，當天記空手，原因是最後一次的那一個。訊號程式其他的失敗（例如 `signal_failed:market_data_missing`）當下就是當天的結論，不再問。兩邊那天都沒抓到（資料工作向行情服務要不到，而且舊 Paper 15:00 被鎖、暫停、那一步在抓檔之前就失敗或抓失敗）bot 就沒有檔、當天空手。
- 契約：訊號綁的是證據檔的近月。舊 Paper 的檔是它在 15:00 當下向永豐查到的近月；資料工作的檔是照行事曆算的近月與次月（和 bot 同一條規則：結算日當天起近月是下一個月份），行情服務照這兩個月份向永豐要。bot 另外要求它就是行事曆上當晚夜盤的近月，不是就記 `signal_contract_not_front_month`、不進場。結算日當天，行事曆上當晚的近月已經是次月：資料工作的檔抓的就是次月，訊號用次月的日盤算，bot 進場的也是次月；只有舊 Paper 的檔時，它抓的是次月才會這樣，抓的還是到期的那個月份時 bot 不進場。2026-11-18 結算日第一次碰到：舊 Paper 那天的夜盤證據算出 `signal_contract_eligible` true，這個策略要近月離最後交易日超過 2 個交易日，所以它 15:00 向永豐查到的近月是次月 202612，不是到期的 202611（從欄位推得，檔本身沒讀；兩份檔的直接比對要等下一個結算日 2026-12-16）。研究的日線在結算日那一天近月還是到期的那個月份，所以研究在結算日與它前兩個交易日都沒有交易；bot 與舊 Paper 只有前兩個交易日一定沒有，資料工作上主機之後，結算日當晚 bot 照次月的日盤判斷。
- 市場狀態：這個策略的市場狀態是訊號程式自己算的，規格是凍結的策略版本寫明的 `rules/market-regime/tmf-daily-1.0.0.yaml`，用每天成交量最大的 TMF 契約的日盤收盤，算到當天為止（當天的收盤來自證據檔）：收盤高於 120 日均線且 60 日報酬不低於 5% 是 Bull，低於均線且報酬不高於 -5% 是 Bear，其餘 Sideway；20 日波動不高於它之前 252 個值的 30 百分位是 Low，不低於 70 百分位是 High，其餘 Normal；資料不夠是 `uncertain`。凍結規則只在 Bull 配 Normal 或 High 時進場，多空都可以。bot 不用 `market summary`、`market indicators` 另外算一次（那是給日盤策略用的 3.0.0 規格，看 TX、看前一個交易日）；它核對答案：有方向時，答案裡的市場狀態必須是凍結版本（`regime_eligibility`）寫明可以進場的狀態與方向，訊號程式自己也說合格，不然記 `signal_invalid`。舊 Paper 的夜盤進場用的是同一個答案（只收 Bull 而且合格），研究也是同一個算法。這個市場狀態沒有信心分數；凍結規則的「信心至少 0.70」在這裡沒有另外一關，舊 Paper 送夜盤進場時把信心記成 1.0。
- 對答案的其他檢查：照舊 Paper 收夜盤訊號時的那幾項。答案必須是這個策略、這個版本、當天的，是「當晚夜盤進場、清晨 05:00 前歸零」的那一種，沒有讀未來的成交價，不帶任何風控或下單的核准，市場狀態的方向是 Bull、Bear、Sideway、`uncertain` 其中一個，而且回報它讀的證據檔剛好一份；有方向時到期、參考樣本、衝擊與波幅四個旗標都要成立，日盤的開高低收不能標成不完整，近月要是六位數的月份。任何一項不符記 `signal_invalid`、不進場。
- 進場價與期限：凍結規則是當天 15:00 夜盤開盤進場，研究用夜盤的開盤價。舊 Paper 15:00 那一步先對帳、抓檔、跑訊號程式再送單，整步期限 10 分鐘。bot 每分鐘第 5 秒看一次：資料工作的檔收盤後就有，15:00:05 那一次就問得到訊號；只有舊 Paper 的檔時要等它 15:00 抓好，最快是 15:01:05；有方向才要報價，做多用賣價加滑價、放空用買價減滑價。`entry_grace_seconds: 600`（到 15:10:00 前）是等檔、跑訊號程式（最多等 170 秒，和舊 Paper 給的相同）與報價的時間；成交時已經超過就記當天沒進場，不補單。進場時間加上這段時間不能跨過午夜，設定檔會被拒絕。
- 出場價：凍結規則是隔天清晨 05:00 夜盤收盤時歸零，研究用夜盤的收盤價。舊 Paper 在 04:50 平倉；bot 的 `exit_time` 也是 04:50，進場隔一個日曆日的 04:50 起第一個讀得到行情的 tick 出場（原因 `strategy_exit`），做多用買價減滑價、放空用賣價加滑價。週五進場的在週六清晨出場。到 05:00 收盤還有部位，只會是 bot 沒醒著或那十分鐘一直讀不到行情：下一次有盤時（當天是交易日就是 08:45，週六就是下週一 08:45）第一個讀得到行情的 tick 出場，原因 `late_exit`。
- 停損：凍結規則沒有停損，研究的每一筆都抱到夜盤收盤。384 點是舊 Paper 給夜盤這一筆的保護性停損（連成本的計畫損失 4,000 元），bot 用同一個數字，從自己的成交價起算。每分鐘看一次成交價，整個夜盤到 05:00 收盤前另看進場後創的新低（放空是新高）。停損出場的那一晚不再進場。
- 帳戶層：舊 Paper 在帳戶口數已滿、有未完成的委託等情況不進場；bot 各記各的帳，沒有這些限制。
- 每日資料：TMF 日線與證據檔都在舊 Paper 的行情資料夾裡，由啟動 bot 的那一層唯讀掛進來；bot 自己不同步、不擷取。
- 行事曆的邊界：休市表有 2026 與 2027 兩年。12 月的結算日起近月是隔年 1 月，要有隔年的休市表才查得到它的最後交易日；2027-12-15 起（近月是 2028 年 1 月）在補上 2028 的休市表以前，bot 每天記 `expiry_unverified`、不看檔也不問訊號。休市表只記哪幾天休市，沒有記哪個交易日晚上不開夜盤：期交所 116 年開休市日期表（台期交字第1150003597號）唯一提到夜盤的地方是農曆春節前最後一個交易日 2027-02-01，寫明當天 15:00 的盤後時段照常交易到隔天 05:00、交易歸屬 2027-02-11，所以 2027 年排定的交易日沒有已知不開夜盤的晚上；颱風等臨時休市則日盤與夜盤一起停。真的遇到不開夜盤的晚上而訊號有方向時，bot 要到的報價會是過期的（`quote_unavailable:quote_stale`），進不了場。
- 重播：`tick --now` 重播過去某一天時，bot 讀的是資料夾裡那一天的證據檔（檔名帶的是當時的 release，哪一個 release 都讀），訊號程式照那一天算。

## 輸出與 Exit Code

stdout 最後一行是 JSON envelope：`schema_version`、`tool`、`command`、`run_id`、`timestamp`、`status`、`data`、`error`。`data` 一律帶
`simulated: true`、`broker_order_created: false`、`account_queries: false`、`order_effect: none`、`live_effect: none`。

| Exit | 意思 |
| --- | --- |
| 0 | 成功（包含「今天不做」與「這一分鐘讀不到行情」） |
| 2 | 設定檔或參數無效（`bot_config_*`、`bot_mode_unsupported`、`bot_plugin_unknown`、`now_invalid`） |

行情讀不到的原因寫在 `skip` 與判斷紀錄裡，例如 `quote_unavailable:market_service_unreachable`、`quote_unavailable:quote_stale`、`opening_window_unavailable:market_login_backoff`；冒號後面是行情服務或 Market Tool 的錯誤碼。行情服務的 Context 還沒有 Owner 確認的永豐連線數時，每一個行情請求都是 `market_login_not_approved`（主機的 `bot-start` 在這種時候不開 bot）。

## 副作用

- `--state-dir/book.sqlite`：帳本，只能新增，UPDATE 與 DELETE 由 trigger 拒絕。
- `--state-dir/heartbeat.json`：`run` 每個 tick 覆寫一次，只有時間與那次的結果。
- D1 把當天的開盤區間存成 `workspace/data/market/realtime/bot-<名稱>-opening-window-<日期>.json`（訊號程式只收這個目錄裡的檔），一天一個，每次判斷都重新向行情服務要、重新寫。開盤區間的 K 棒是行情服務從 08:45 起用逐筆成交組的，所以 D1 在交易日 08:35 到 08:43 每分鐘先向行情服務預約一次（`opening-window-watch`；重複預約由服務從記憶體回答）。預約不寫帳本，`heartbeat.json` 那一分鐘的結果是 `opening_window_watched` 或 `opening_window_watch_failed:<原因>`。沒預約到的那一天，09:01 的判斷是 `opening_window_unavailable:opening_window_not_watched`，當天空手（`workspace/decisions/2026-11-18-opening-window-from-ticks.md`）。
- 在主機上 bot 的容器檔案系統是唯讀的：寫得到的只有 `--state-dir`（主機上那個 bot 自己的資料夾）、上面那個 `realtime` 目錄與 `/tmp`，後兩個只在容器的記憶體裡，容器重啟就清空。

不存秘密、帳號或券商憑證。

## 加一個策略

1. 在 `strategies/bots/` 加一個設定檔，`plugin` 選外掛：`opening_weakness`（D1 專用）、`daily_open`（盤前就有訊號、開盤後進場、當天出場的日盤策略；進場的方向與訊號原因寫在設定檔，凍結規則另外要求訊號日期、市場狀態或開盤跳空時各有一個開關）、`multi_day`（日盤開盤後進場、抱幾個交易日；進場條件、持有天數與到期規則寫在設定檔）、`night_session`（日盤收盤後才有訊號、當晚夜盤進場、隔天清晨夜盤收盤前出場；訊號要當天的日盤 K 棒證據檔）。
2. 現有外掛都不合用時，在 `tools/bot/lib/strategies/` 加一個檔，實作 `entry_window`、`decide_entry`、`exit_reason` 三個方法，並在 `load_strategy` 登記。要向 `backtest signal` 問訊號就用 `signal_runtime.ask`（要整份答案，或訊號程式另外要收參數時用 `ask_envelope`）；會抱超過一盤的外掛另外宣告 `holds_overnight = True`。
3. 開一個新的 bot；其他 bot 不用動。
