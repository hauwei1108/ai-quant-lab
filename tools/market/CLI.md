# Market CLI

Market CLI 提供市場資料與指標，不判斷 Market Regime。

在 Repository 根目錄以 `.\market.cmd` 呼叫；以下契約省略 Windows 啟動器前綴。

```text
market health
market data sync --source finmind --dataset futures-daily --product TX|TMF --start <date> --end <date>
market data sync --source shioaji --dataset futures-kbars --product TX|TMF --start <date> --end <date> [--dry-run]
market data sync --source official-us-close --dataset global-daily --product US-RISK --start <date> --end <date> [--dry-run]
market data sync --source finmind --dataset institutional-derivatives --product TX-INSTITUTIONAL --start <date> --end <date> [--dry-run]
market data sync --source taifex --dataset large-trader-open-interest --product TX-LARGE-TRADER --start <date> --end <date>
market data sync --source taifex --dataset put-call-ratio --product TXO-PUT-CALL --start <date> --end <date>
market data status --product TX|TMF|US-RISK|TX-INSTITUTIONAL|TX-LARGE-TRADER|TXO-PUT-CALL
market data reconcile --source finmind --product TX|TMF --date <date> --primary <session-evidence.json> --output <workspace/data/market/reconciliations/*.json>
market summary --product TX|TMF --session day|night|all [--session-evidence <artifact>]
market indicators --product TX|TMF --indicators <list> [--session-evidence <artifact>]
market curve --product TX|TMF --session day|night [--date <date>]
market curve-history --product TX|TMF --session day|night --start <date> --end <date>
market contract-calendar --product TX|TMF --contract <YYYYMM> [--as-of <date>]
market contracts --product TX|TMF --context <task-context.yaml> --output <workspace/data/market/realtime/*.json>
market session-evidence --product TX|TMF --near-contract <明確代碼> --next-contract <明確代碼> --date <date> [--max-attempts 1-3] [--retry-interval-seconds 0-10] --context <task-context.yaml> --output <workspace/data/market/session-evidence/*.json>
market quote --product TX|TMF --contract <明確券商契約代碼> --max-age-seconds <1-300> --context <task-context.yaml> --output <workspace/data/market/realtime/*.json>
market margin --product TMF --context <task-context.yaml> --output <workspace/data/market/taifex/margins/*.json>
market news --market taiwan-futures
```

`market summary`只會回傳已完整收盤的Session。日盤交易日於台北時間當日13:45後完整；夜盤資料的`date`是夜盤起始交易日，必須等到次日05:00後才完整。若資料源已出現尚未收完的當期夜盤，`--session night`會自動退回上一個完整夜盤，並以`source_latest_date`、`latest_incomplete_session_skipped`、`session_completed_at`揭露；`--session all`若最新交易日含未完成Session則拒絕，避免把部分K棒當作完整證據。

所有資料輸出必須包含來源、截止時間、日夜盤、契約月份及品質警告。

本地資料保存於：

`workspace/data/market/finmind/TaiwanFuturesDaily/<product>/`

Shioaji 歷史分鐘資料保存於：

`workspace/data/market/shioaji/FuturesKbars1m/<TX|TMF>/`

官方美國日收盤資料保存於：

`workspace/data/market/official/GlobalDailyClose/US-RISK/`

FinMind 外資期貨與選擇權部位資料保存於：

`workspace/data/market/finmind/InstitutionalDerivatives/TX-INSTITUTIONAL/`

期交所大額交易人未沖銷部位資料保存於：

`workspace/data/market/taifex/LargeTraderOpenInterest/TX-LARGE-TRADER/`

期交所市場整體 TXO Put/Call 總量資料保存於：

`workspace/data/market/taifex/PutCallRatio/TXO-PUT-CALL/`

`put-call-ratio` 只讀取期交所已合併月選與週選的官方市場總量。程式固定以賣權總量除以買權總量重新計算成交量比與未平倉量比，並核對官方四捨五入比例；分母為零、欄位不完整或同日資料衝突即拒絕。每次同步產生 immutable JSONL、Manifest、來源 URL 與 SHA-256，且沒有帳戶、Order、Paper 或 Live 副作用。官方歷史檔只有交易日期，逐日公布時間為 `UNKNOWN`；因此資料只可作探索回測，`qualification_eligible=false`，不得直接升級策略或進 Paper。

`large-trader-open-interest` 是研究與回測專用的唯讀能力。它直接讀取期交所 TX 期貨與 TXO 選擇權官方下載，固定使用「所有契約」口徑，並將前十大交易人與特定法人中的前十大交易人分開保存。每個完整報告日必須同時具有期貨、買權與賣權兩種身分範圍共六個觀察；缺任一項或出現衝突即拒絕，不補值。官方下載每次最多三個日曆月，因此 CLI 會自動分段後合併為單一不可變 Snapshot。資料只能從報告日後的下一個交易日開始使用，不查帳戶，也沒有 Order、Paper 或 Live 副作用。未來每日決策前能否穩定取得最新報告仍為 `UNKNOWN`。

`institutional-derivatives` 是研究與回測專用的唯讀能力。每個完整交易日必須同時具有外資 TX
期貨、TXO 買權與 TXO 賣權三個觀察；缺任一項、身分重複或欄位無法正規化即拒絕，不補值。
它使用既有 `FINMIND_TOKEN`，不查帳戶，也沒有 Order、Paper 或 Live 副作用。FinMind 文件標示期貨約
18:00、選擇權約 16:00 更新，但實際能否在每日研究排程前穩定取得仍為 `UNKNOWN`；若未來用於
Paper，必須另行驗證當日可用性。原始 Snapshot 保留於本機忽略路徑，不提交 Repository。

`global-daily` 是研究與回測專用的唯讀能力。`US-RISK` 只保留三個來源在同一美國日期皆完整時的交集：FRED 公開 CSV 的 `SP500`、`NASDAQCOM`，以及 Cboe 官方歷史 CSV 的 `VIX`。它不需要秘密、不查帳戶，也沒有 Order、Paper 或 Live 副作用。每次同步新增 immutable JSONL、Manifest 與 selector index；缺少任一來源或無完整交集即拒絕，不補值。

這些日收盤值能否在每個臺灣日盤開盤前穩定取得，目前是 `UNKNOWN`。研究結果不得直接把這項能力視為可營運訊號；未來若進 Paper，當日資料缺漏或時間無法驗證必須保持空手。來源內容仍受 FRED／Nasdaq／Cboe 各自使用條款約束，Repository 不提交原始 Snapshot。

`futures-kbars` 是研究與回測專用的唯讀能力：每次請求最多 30 個日曆日，只登入行情服務並取得
`TXFR1`／`TXFR2` K 棒；固定 `account_queries=false`、`subscribe_trade=false`，且沒有 Order、Paper 或
Live 副作用。`TXFR1` 是唯一訊號來源，每個可用日必須有恰好 300 根 08:46–13:45 連續分鐘棒；
多日請求中的不完整日或衝突重複日逐日排除，不補值。完全相同的 provider 重送列可確定性合併；
同時間但 OHLCV 不同仍視為衝突。`TXFR2` 只供 roll observation，稀疏、無成交或被排除的日期不得
用於訊號，也不得阻塞完整 `TXFR1`。每次成功同步新增 immutable JSONL、Manifest 與 selector index。

每次同步產生帶有唯一Snapshot ID的不可變 JSONL 分區、Manifest 與 SHA-256；相同日期
範圍再次同步也不得覆寫舊檔。`latest-index.json`只作可變選取器，不得充當歷史決策證據；
使用資料的CLI會記錄實際選中Manifest與Dataset雜湊，且較新的Snapshot覆蓋同鍵舊資料列。

已支援指標：

- `sma20`
- `sma60`
- `sma120`
- `return1`
- `return60`
- `volatility20`
- `volatility20_p30_252`
- `volatility20_p70_252`
- `atr14`

`sma120`、`return60` 與兩個 `volatility20` 歷史分位提供 Regime Specification 1.0.0 所需的確定性證據。30%／70% 分位只使用最新交易日前的 252 個完整 20 日年化波動觀察，不包含當日；CLI 仍不輸出 Bull／Bear／Sideway 或 High／Normal／Low，最終 Regime 由 Market Agent 判斷。

## 期限結構契約

`market curve` 回傳指定日期（省略時為最新可用日期）的原始非價差契約曲線，以及依下列固定規則選出的近月與次近月：

1. 只接受 `YYYYMM` 單一契約，排除 `YYYYMM/YYYYMM` 價差契約。
2. 排除契約月份早於交易日月份、成交量不大於零或有效價格不大於零的資料列。
3. 日盤價格優先使用正值 `settlement_price`，否則使用 `close`；夜盤使用 `close`。
4. 依契約月份由近到遠排序，前兩個為近月與次近月。
5. 只有兩者相鄰一個日曆月時才是完整曲線；月份不相鄰時保留原始契約證據，但不產生可研究的斜率。

完整曲線輸出：

- `spread_points = next_price - near_price`
- `price_ratio = next_price / near_price`
- `monthly_slope = (next_price / near_price - 1) / month_gap`
- 近月／次近月的價格欄位、成交量與未平倉量
- 被排除資料列計數、選約規則及品質警告

`market curve-history` 對指定期間逐日套用完全相同的規則，只輸出資料可用率、排除原因、斜率分布（p10／p30／p50／p70／p90）與最新完整觀察，不輸出策略訊號。分布統計使用指定期間內的所有完整曲線，只能用於研究描述；Backtest 訊號若使用歷史分位，仍必須在每個決策日排除當日與未來資料。

Market CLI 不會把正／負斜率解讀為 long、short、Carry 優勢、Regime 或任何交易決策。

## 即時行情

- `contracts`及`quote`只在活動Context明確批准`sinopac_shioaji`的`production_market_data`唯讀登入時可用。
- Market Tool只取得契約與行情，不查詢帳戶、持倉、委託或交易回報；登入固定`subscribe_trade=false`，不啟用CA，也沒有下單效果。
- `contracts`排除`R1`／`R2`連續契約，輸出永豐明確契約代碼、交割月份及供內部Paper Event使用的Canonical Contract。
- `quote`必須指定永豐明確契約代碼，不替Agent選月；輸出來源時間、接收時間、`Asia/Taipei`、資料年齡、Bid／Ask及成交價。每筆輸出另包含`source_timestamp`，封存原始`ts`、數值精度與正規化方式。
- `opening-observation` 只在台北時間 08:47 之後讀取當日指定契約已完成的 08:46 一分鐘 K 棒，輸出 OHLCV、明確交割月份與完成時間。它忽略 08:47 之後的 K 棒，不做趨勢判斷、不查帳戶且沒有委託效果；資料時間、契約或 08:46 棒無法唯一驗證即拒絕。
- 數值`ts`預設依 Shioaji 文件作 Unix timestamp 解析。只有標準解析結果恰好快本機八小時、且將同一數值視為台北牆上時間後仍在既有新鮮度範圍時，才標記`source_timestamp.normalization=taipei_wall_clock_epoch_repaired`；其他未來時間或過期資料仍拒絕，絕不無條件減八小時。
- 資料超過`--max-age-seconds`、時間晚於本機超過5秒、契約不符或價格無效時，以非零Exit Code保留異常Artifact並阻斷後續標價。
- 輸出只能位於`workspace/data/market/realtime/`且不可覆寫。即時行情不代表Market Regime、Signal、Portfolio Decision或Risk Approval。

## 完整日盤營運證據與延遲對帳

- `session-evidence`只在活動Context批准永豐正式行情唯讀登入時使用。它要求Agent先用
  `contracts`選定明確相鄰近月與次近月，不替Agent選約。
- 每個契約必須唯一驗證恰好300根連續一分鐘K棒，第一根08:46、最後一根13:45；
  任一缺根、重複、時間映射不唯一、OHLCV無效、月份不相鄰或雜湊失敗即fail-closed。
- `--max-attempts`最多3次，只重試可能恢復的資料依賴錯誤；契約、Context或權限錯誤不重試。
  這不等於Automation缺Start Ledger的排程重試。
- Artifact只能寫入`workspace/data/market/session-evidence/`且不可覆寫，固定揭露
  `read_only: true`、`account_queries: false`、`subscribe_trade: false`及`order_effect: none`。
- `summary`與`indicators`可用`--session-evidence`把同日完整日盤覆蓋在FinMind歷史序列末端；
  原始FinMind Snapshot不會被改寫。
- `data reconcile`在FinMind延遲資料可用後比對同日近次月，輸出不可變對帳Artifact。
  交易日、Session、商品、交割月份與OHLC是決策關鍵欄位，必須完全相符；任一缺漏或
  不一致時Exit Code為4、停止後續新增風險並告警。
- 成交量是跨來源診斷欄位。Shioaji分鐘K棒與FinMind／交易所日彙總的統計口徑不保證
  相同；只有成交量不同時回傳
  `matched_with_noncritical_volume_difference`、Exit Code 0，保存絕對及相對差值，
  但不單獨停止新風險或建立重大異常。不得用任意百分比容忍值隱藏差異。
- 對帳永不回寫已完成交易；分級規則由
  `rules/active-market-source-reconciliation-policy.yaml`選取的版本化政策約束。

`market margin`直接讀取臺灣期貨交易所「股價指數類」保證金一覽表，保存TMF結算、維持、原始保證金、官方更新日及來源網址。它不包含永豐可能加收的帳戶別保證金；Paper／Live必須採官方、券商及人類確認值中的較高者。

## TX／TMF 契約日曆

`market contract-calendar` 使用版本化 `rules/product-specs/tx-1.0.0.json`。官方規格為：

- 月份契約最後交易日是交割月份第三個星期三。
- 若該日為假日或因不可抗力未能交易，順延至最近的下一營業日。
- 最後結算日同最後交易日。

歷史月份以 Market Tool 已驗證的指定商品日盤交易日期確認是否需要順延；指定 `--as-of` 時，另回傳該日到最後交易日的帶符號交易日數。`0` 代表最後交易日，`1` 代表還有一個後續交易日，負數代表已到期。

TMF Product Spec 固定每點新臺幣10元、日盤08:45–13:45、夜盤15:00–次日05:00，並保存交易所來源及當時保證金參考。保證金可能變動，Paper／Live仍須使用Broker Tool的當時證據。

若名目最後交易日晚於本地資料截止日，只回傳名目日期、`future_unverified` 與警告，不宣稱假日調整已驗證，也不回傳交易日距離。CLI 只提供日曆事實，不決定何時退出或是否交易。

## Exit Code 與副作用

- `0`：成功。
- `2`：輸入、日期或期間無效。
- `3`：能力或秘密不可用。
- `4`：資料缺漏、來源不一致、雜湊不符或指定日期沒有資料。
- `7`：不可變Artifact已存在，拒絕覆寫。
- `6`：外部服務或未預期錯誤。

`curve`、`curve-history`、`summary`、`indicators`、`status`、`contracts`、`quote`、
`session-evidence`、`data reconcile`與`health`都沒有委託效果；會保存證據的命令只能建立
不可變Artifact。`data sync`會新增不可變資料Snapshot與Manifest。

`market news` 在新聞來源 Tool 尚未建立前回傳能力不可用，不得自行網搜後假裝是 CLI 結果。
