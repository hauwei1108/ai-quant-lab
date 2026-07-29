# Market CLI

Market CLI 提供市場資料與指標，不判斷 Market Regime。

在 Repository 根目錄以 `.\market.cmd` 呼叫；以下契約省略 Windows 啟動器前綴。

```text
market health
market data sync --source finmind --dataset futures-daily --product TX|TMF --start <date> --end <date>
market data status --product TX|TMF
market summary --product TX|TMF --session day|night|all
market indicators --product TX|TMF --indicators <list>
market curve --product TX|TMF --session day|night [--date <date>]
market curve-history --product TX|TMF --session day|night --start <date> --end <date>
market contract-calendar --product TX|TMF --contract <YYYYMM> [--as-of <date>]
market contracts --product TX|TMF --context <task-context.yaml> --output <workspace/data/market/realtime/*.json>
market quote --product TX|TMF --contract <明確券商契約代碼> --max-age-seconds <1-300> --context <task-context.yaml> --output <workspace/data/market/realtime/*.json>
market margin --product TMF --context <task-context.yaml> --output <workspace/data/market/taifex/margins/*.json>
market news --market taiwan-futures
```

`market summary`只會回傳已完整收盤的Session。日盤交易日於台北時間當日13:45後完整；夜盤資料的`date`是夜盤起始交易日，必須等到次日05:00後才完整。若資料源已出現尚未收完的當期夜盤，`--session night`會自動退回上一個完整夜盤，並以`source_latest_date`、`latest_incomplete_session_skipped`、`session_completed_at`揭露；`--session all`若最新交易日含未完成Session則拒絕，避免把部分K棒當作完整證據。

所有資料輸出必須包含來源、截止時間、日夜盤、契約月份及品質警告。

本地資料保存於：

`workspace/data/market/finmind/TaiwanFuturesDaily/<product>/`

每次同步產生不可變 JSONL 分區、Manifest 與 SHA-256。摘要與指標會驗證雜湊後才讀取。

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
- 數值`ts`預設依 Shioaji 文件作 Unix timestamp 解析。只有標準解析結果恰好快本機八小時、且將同一數值視為台北牆上時間後仍在既有新鮮度範圍時，才標記`source_timestamp.normalization=taipei_wall_clock_epoch_repaired`；其他未來時間或過期資料仍拒絕，絕不無條件減八小時。
- 資料超過`--max-age-seconds`、時間晚於本機超過5秒、契約不符或價格無效時，以非零Exit Code保留異常Artifact並阻斷後續標價。
- 輸出只能位於`workspace/data/market/realtime/`且不可覆寫。即時行情不代表Market Regime、Signal、Portfolio Decision或Risk Approval。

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
- `4`：資料缺漏、雜湊不符或指定日期沒有資料。
- `6`：外部服務或未預期錯誤。

`curve`、`curve-history`、`summary`、`indicators`、`status`、`contracts`、`quote`與`health`都是唯讀命令；`contracts`與`quote`會保存不可變即時證據，`data sync`會建立不可變資料分區與Manifest。

`market news` 在新聞來源 Tool 尚未建立前回傳能力不可用，不得自行網搜後假裝是 CLI 結果。
