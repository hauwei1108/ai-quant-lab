# Market CLI

Market CLI 提供市場資料與指標，不判斷 Market Regime。

在 Repository 根目錄以 `.\market.cmd` 呼叫；以下契約省略 Windows 啟動器前綴。

```text
market health
market entitlement
market data source-check --source taifex --dataset futures-daily|institutional-derivatives --product TX|TMF|TX-INSTITUTIONAL --date <date> [--compare-primary] [--dry-run]
market data ensure --dataset futures-daily|institutional-derivatives --product TX|TMF|TX-INSTITUTIONAL --start <date> --end <date> [--dry-run]
market data sync --source finmind --dataset futures-daily --product TX|TMF --start <date> --end <date>
market data sync --source finmind --dataset option-daily --product TXO-OPTION-DAILY --start <date> --end <date> [--dry-run]
market data sync --source finmind --dataset margin-maintenance-all --product TAIWAN-MARGIN-MAINTENANCE-ALL --start <date> --end <date-within-367-calendar-days> [--dry-run]
market data sync --source finmind --dataset securities-lending-all --product TAIWAN-SECURITIES-LENDING-ALL --start <date> --end <date-within-367-calendar-days> [--dry-run]
market data project --dataset securities-lending-fee-crowding --start <date> --end <date>
market data compare-projections --dataset securities-lending-fee-crowding --left-sha256 <data-sha256> --right-sha256 <data-sha256>
market data sync --source finmind --dataset tx-txo-dealer-volume --product TX-TXO-DEALER-VOLUME --start <date> --end <date-within-367-calendar-days> [--dry-run]
market data migrate --product TXO-OPTION-DAILY --delete-legacy [--legacy-root <path>]
market data sync --source finmind --dataset stock-daily-all --product TAIWAN-STOCK-DAILY-ALL --start <date> --end <same-date> [--dry-run]
market data sync --source finmind --dataset stock-breadth-four-digit --product TAIWAN-FOUR-DIGIT-BREADTH --start <date> --end <date> [--dry-run]
market data sync --source finmind --dataset intraday-return-dispersion-four-digit --product TAIWAN-FOUR-DIGIT-INTRADAY-RETURN-DISPERSION --start <date> --end <date> [--dry-run]
market data sync --source finmind --dataset weak-close-breadth-four-digit --product TAIWAN-FOUR-DIGIT-WEAK-CLOSE-BREADTH --start <date> --end <date> [--dry-run]
market data sync --source finmind --dataset foreign-buy-breadth-four-digit --product TAIWAN-FOREIGN-BUY-BREADTH --start <date> --end <date> [--dry-run]
market data sync --source finmind --dataset foreign-trust-agreement-breadth-four-digit --product TAIWAN-FOREIGN-TRUST-AGREEMENT-BREADTH --start <date> --end <date> [--dry-run]
market data sync --source finmind --dataset foreign-trust-disagreement-breadth-four-digit --product TAIWAN-FOREIGN-TRUST-DISAGREEMENT-BREADTH --start <date> --end <date> [--dry-run]
market data sync --source finmind --dataset foreign-trust-agreement-close-value-four-digit --product TAIWAN-FOREIGN-TRUST-AGREEMENT-CLOSE-VALUE --start <date> --end <date> [--dry-run]
market data sync --source finmind --dataset total-margin-purchase-money --product TAIWAN-TOTAL-MARGIN-PURCHASE-MONEY --start <date> --end <date> [--dry-run]
market data sync --source finmind --dataset down-turnover-share-four-digit --product TAIWAN-DOWN-TURNOVER-SHARE --start <date> --end <date> [--dry-run]
market data sync --source finmind --dataset top10-turnover-concentration-four-digit --product TAIWAN-TOP10-TURNOVER-CONCENTRATION --start <date> --end <date> [--dry-run]
market data sync --source finmind --dataset day-trading-breadth-four-digit --product TAIWAN-DAY-TRADING-BREADTH --start <date> --end <date> [--dry-run]
market data sync --source finmind --dataset sbl-short-pressure-four-digit --product TAIWAN-SBL-SHORT-PRESSURE --start <date> --end <date> [--dry-run]
market data sync --source finmind --dataset margin-short-covering-breadth-four-digit --product TAIWAN-MARGIN-SHORT-COVERING-BREADTH --start <date> --end <date> [--dry-run]
market data sync --source finmind --dataset leveraged-inverse-etf-attention --product TAIWAN-LEVERAGED-INVERSE-ETF-ATTENTION --start <date> --end <date> [--dry-run]
market data sync --source finmind --dataset large-holder-share-four-digit --product TAIWAN-FOUR-DIGIT-LARGE-HOLDER-SHARE --start <date> --end <same-date> [--dry-run]
market data sync --source shioaji --dataset futures-kbars --product TX|TMF --start <date> --end <date> [--session day|night] [--dry-run]
market data sync --source finmind --dataset futures-kbars-from-tick --product TX|TMF --start <date> --end <date> [--session day|night] [--dry-run]
market data sync --source official-us-close --dataset global-daily --product US-RISK --start <date> --end <date> [--dry-run]
market data sync --source finmind --dataset institutional-derivatives --product TX-INSTITUTIONAL|TX-DEALER-HEDGING --start <date> --end <date> [--dry-run]
market data sync --source taifex --dataset large-trader-open-interest --product TX-LARGE-TRADER --start <date> --end <date>
market data sync --source taifex --dataset put-call-ratio --product TXO-PUT-CALL --start <date> --end <date>
market data sync --source taifex --dataset closing-bid-ask --product TAIFEX-TX-CLOSING-BID-ASK --start <YYYY-01-01> --end <YYYY-12-31> --archive <official-YYYY_fut.zip>
market data sync --source twse --dataset market-breadth --product TWSE-BREADTH --start <date> --end <date>
market data sync --source twse --dataset sector-total-return --product TWSE-ELECTRONIC-FINANCIAL-TOTAL-RETURN --start <date> --end <date>
market data sync --source finmind --dataset taiex-price-index --product TAIEX-PRICE-INDEX --start <date> --end <date> [--dry-run]
market data sync --source finmind --dataset taiex-tpex-total-return-relative --product TAIWAN-TAIEX-TPEX-TOTAL-RETURN-RELATIVE --start <date> --end <date> [--dry-run]
market data sync --source finmind --dataset government-bank-buy-sell-support --product TAIWAN-GOVERNMENT-BANK-BUY-SELL-SUPPORT --start <date> --end <date> [--dry-run]
market data sync --source finmind --dataset market-cap-narrow-leadership --product TAIWAN-MARKET-CAP-NARROW-LEADERSHIP --start <date> --end <date> [--dry-run]
market data status --product TX|TMF [--dataset futures-kbars|futures-kbars-from-tick] [--session day|night]
market data status --product TX|TMF|TAIEX-PRICE-INDEX|US-RISK|TX-INSTITUTIONAL|TX-DEALER-HEDGING|TX-LARGE-TRADER|TXO-PUT-CALL|TWSE-BREADTH|TWSE-ELECTRONIC-FINANCIAL-TOTAL-RETURN|TAIWAN-TAIEX-TPEX-TOTAL-RETURN-RELATIVE|TAIWAN-MARKET-CAP-NARROW-LEADERSHIP|TAIWAN-FOUR-DIGIT-BREADTH|TAIWAN-FOUR-DIGIT-INTRADAY-RETURN-DISPERSION|TAIWAN-FOUR-DIGIT-WEAK-CLOSE-BREADTH|TAIWAN-FOREIGN-BUY-BREADTH|TAIWAN-FOREIGN-TRUST-AGREEMENT-BREADTH|TAIWAN-FOREIGN-TRUST-AGREEMENT-CLOSE-VALUE|TAIWAN-TOTAL-MARGIN-PURCHASE-MONEY|TAIWAN-MARGIN-MAINTENANCE-ALL|TAIWAN-SECURITIES-LENDING-ALL|TAIWAN-DOWN-TURNOVER-SHARE|TAIWAN-TOP10-TURNOVER-CONCENTRATION|TAIWAN-DAY-TRADING-BREADTH|TAIWAN-SBL-SHORT-PRESSURE|TAIWAN-MARGIN-SHORT-COVERING-BREADTH|TAIWAN-LEVERAGED-INVERSE-ETF-ATTENTION|TAIWAN-FOUR-DIGIT-LARGE-HOLDER-SHARE
market data reconcile --source finmind --product TX|TMF --date <date> --primary <session-evidence.json> --output <workspace/data/market/reconciliations/*.json>
market summary --product TX|TMF --session day|night|all [--session-evidence <artifact>]
market indicators --product TX|TMF --indicators <list> [--session-evidence <artifact>]
market curve --product TX|TMF --session day|night [--date <date>]
market curve-history --product TX|TMF --session day|night --start <date> --end <date>
market contract-calendar --product TX|TMF --contract <YYYYMM> [--as-of <date>]
market contracts --product TX|TMF --context <task-context.yaml> --output <workspace/data/market/realtime/*.json>
market session-evidence --product TX|TMF --near-contract <明確代碼> --next-contract <明確代碼> --date <date> [--max-attempts 1-3] [--retry-interval-seconds 0-10] [--allow-historical-rehearsal] --context <task-context.yaml> --output <workspace/data/market/session-evidence/*.json>
market quote --product TX|TMF --contract <明確券商契約代碼> --max-age-seconds <1-300> --context <task-context.yaml> --output <workspace/data/market/realtime/*.json>
market serve --context <task-context> --socket <絕對路徑> --state-dir <絕對路徑> [--socket-gid <gid>] [--daily-login-limit 1-200] [--idle-seconds 60-3600] [--restart-when-changed <絕對路徑>] [--check]
market margin --product TMF --context <task-context.yaml> --output <workspace/data/market/taifex/margins/*.json>
market news --market taiwan-futures
```

`market entitlement` 只讀取 FinMind 官方 `user_info` 的目前使用次數與每小時額度，並依已登錄方案
正規化為 `free`、`backer`、`sponsor` 或 `sponsor_pro`。命令不回傳 Token、Email、帳戶識別或
原始 provider payload，不寫入 Workspace，也沒有 Order、Paper、Risk、Broker 或 Live 副作用；
額度不符合已登錄方案時拒絕推測會員層級。

`data source-check` 是不寫入資料 selector 的唯讀備援驗證。它只接受精確指定日期，官方
OpenAPI 沒有該日即拒絕，不將最新日冒充要求日期。期貨只核對 TX／TMF 單一月份契約；
外資資料必須完整包含 TX 期貨、TXO 買權與賣權。`--compare-primary` 用既有 FinMind
取數比對相同身分的價格、成交量、結算價、未平倉量或四個法人數量欄位；缺列、多列及
任一差異明列且 exit 4。僅解析成功為 `parsed_unverified`，一致為 `matched`，兩者都
不授予來源切換、Signal 或交易權限。輸出只含雜湊、數量和有界差異，不保存原始資料。
官方中文 CSV 與 Swagger 英文欄位只經固定字典對應，重複欄名（包含對應後衝突）、
缺整欄及列寬錯誤都拒絕。官方 `-`／`NULL` 報價缺值使用既有數值 sentinel，另保留
`unavailable_price_fields` 並回報 `incomplete_quote_count`；不能視為有效零價格。
`matched` 只證明指定欄位等價，不證明缺值可交易。精度比較不經浮點或 Decimal 捨入。

`data ensure` 只用於上述三個凍結資料集。優先使用已驗 SHA、涵蓋要求交易日期與前一
交易日期、且實際最早資料涵蓋要求起日的不可變快照；不足時先取 FinMind，只有登錄的連線／HTTP／資料尚不可用錯誤
才考慮 TAIFEX。主來源已有該日部分資料時不混用，不以備援覆蓋已存在的主來源日期。
不完整歷史不能靠最新日 API 補造；本機雜湊／契約失敗、必要合約或 Session 缺漏仍拒絕。
每次回報 selected_provider、是否沿用快照及主來源失敗碼，不因策略訊號選擇供應商。

備援快照以真實 `source=taifex` 保存在既有邏輯資料根的 `providers/taifex/`，有自己的
不可變資料／Manifest與選取索引，不改寫原 FinMind index 或資料。Market／Backtest 的
多快照 reader 只補原來源完全沒有的日期；原版 reader 忽略此子目錄，格式可回退，
但主來源仍不足時舊版只能拒絕／cash，不能把格式相容宣稱為營運正常。
起日與最近日期查核不冒充所有歷史交易日完整性；原策略的歷史充分性檢查仍必須通過。
備援索引的讀取、追加、原子發布由同一跨程序鎖保護，不能因並行成功而遺失日期。
期貨主來源的 ensure 與 bounded Signal reader 共用歷史前綴選擇：優先使用涵蓋要求起日、
截止不超過要求日且進度最遠的完整快照，同截止採最後發布者；再納入其後更新與未被
它覆蓋的尾段。不讓已被取代的舊索引引用阻擋隔日更新或補缺；所有選定快照及目前
reader 仍會讀到的實體 manifest／資料保持嚴格檢查。現用前綴或後續更新缺檔仍拒絕，
不退回旧版掩蓋毀損；不以未來快照退休必要歷史引用，也不改寫或刪除原索引。
正式啟用需配對支援 ensure 的 Runtime 與 Host；不能只更新 Host。資料來源驗證及日常
輸入不授予任何交易權限，Risk／Broker／原策略資料充分性檢查仍照原路徑執行。

`market summary`只會回傳已完整收盤的Session。日盤交易日於台北時間當日13:45後完整；夜盤資料的`date`是夜盤起始交易日，必須等到次日05:00後才完整。若資料源已出現尚未收完的當期夜盤，`--session night`會自動退回上一個完整夜盤，並以`source_latest_date`、`latest_incomplete_session_skipped`、`session_completed_at`揭露；`--session all`若最新交易日含未完成Session則拒絕，避免把部分K棒當作完整證據。

所有資料輸出必須包含來源、截止時間、日夜盤、契約月份及品質警告。

本地資料保存於：

`workspace/data/market/finmind/TaiwanFuturesDaily/<product>/`

FinMind Sponsor 指定日期全市場證券日資料保存於：

`workspace/data/market/finmind/TaiwanStockPrice/TAIWAN-STOCK-DAILY-ALL/`

`stock-daily-all` 每次只接受一個日期，使用 FinMind `TaiwanStockPrice` 的 Sponsor
全市場模式，不傳入單一 `stock_id`。來源會混合上市、上櫃、興櫃股票與 ETF、權證等證券，
且不提供該日的歷史市場歸屬；因此 Artifact 固定標示
`market_scope=twse_tpex_emerging_mixed`、`historical_market_membership=unavailable`、
`research_only=true`、`qualification_eligible=false`。不得以目前的 `TaiwanStockInfo`
回填歷史市場別，否則會產生存續與轉板偏誤；也不得把此資料冒充 `TWSE-BREADTH`。
每次成功同步只建立不可變 JSONL、Manifest 與 SHA-256，沒有 Order、Paper、Risk、Broker
或 Live 副作用。

FinMind 全台四碼混合市場廣度保存於：

`workspace/data/market/finmind/TaiwanStockPriceBreadth/TAIWAN-FOUR-DIGIT-BREADTH/`

`stock-breadth-four-digit` 對每個指定日期使用相同 Sponsor 全市場資料，只保留代碼符合
`^[1-9][0-9]{3}$` 的證券；`spread > 0` 計為上漲、`spread < 0` 計為下跌，只有正價格且
`spread == 0` 才計為持平。廣度分母只含上漲與下跌。這是刻意穩定、無需目前成分股清單的
歷史 universe，但仍混合上市、上櫃、興櫃與 TDR，不稱為普通股或 TWSE 股票資料。
Artifact 固定 `research_only=true`、`qualification_eligible=false`，只能從下一交易日使用，
不得授予 Signal、Paper、Risk、Broker、Automation、部署或 Live 權限。

FinMind 全台四碼證券日內報酬分散度保存於：

`workspace/data/market/finmind/TaiwanStockPriceIntradayReturnDispersion/TAIWAN-FOUR-DIGIT-INTRADAY-RETURN-DISPERSION/`

`intraday-return-dispersion-four-digit` 對每個指定日期使用 Sponsor `TaiwanStockPrice` 全市場資料，
只保留代碼符合 `^[1-9][0-9]{3}$` 且開盤、收盤皆為正的證券。每檔日內報酬固定為
`close / open - 1`；先取全市場中位數，再取各檔報酬距離中位數的中位數，形成
`intraday_return_mad`。這個穩健分散度不會被少數極端股票主導，每日至少需要 500 檔合格證券。
資料混合上市、上櫃、興櫃與 TDR，精確每日定稿時間為 `UNKNOWN`，只能從下一交易日使用。
Artifact 固定只供本機 Research 與淘汰，不得授予 Signal、Paper、Risk、Broker、Automation、
部署或 Live 權限。

FinMind 全台四碼證券隔夜缺口收回廣度保存於：

`workspace/data/market/finmind/TaiwanStockPriceGapRejectionBreadth/TAIWAN-FOUR-DIGIT-GAP-REJECTION-BREADTH/`

`gap-rejection-breadth-four-digit` 對每個指定日期使用 Sponsor `TaiwanStockPrice` 全市場資料，
只保留代碼符合 `^[1-9][0-9]{3}$` 且前收、開盤、收盤皆為正的證券。前收固定由
`close - spread` 重建；開盤相對前收跌或漲至少 0.5% 才算顯著跳空。向下跳空後收盤高於開盤
計入 `down_gap_rejection_share`，向上跳空後收盤低於開盤計入 `up_gap_rejection_share`；每日合格
四碼證券至少 500 檔。資料混合上市、上櫃、興櫃與 TDR，不使用目前成分股名單回填歷史身分。
精確每日定稿時間為 `UNKNOWN`，訊號只能從下一交易日使用。Artifact 固定只供本機 Research
與淘汰，不得授予 Signal、Paper、Risk、Broker、Automation、部署或 Live 權限。

FinMind 全台四碼證券弱勢收盤廣度保存於：

`workspace/data/market/finmind/TaiwanStockPriceWeakCloseBreadth/TAIWAN-FOUR-DIGIT-WEAK-CLOSE-BREADTH/`

`weak-close-breadth-four-digit` 對每個指定日期使用 Sponsor `TaiwanStockPrice` 全市場資料，只保留
代碼符合 `^[1-9][0-9]{3}$`、最高價／最低價／收盤價為正、且最高價大於最低價的證券。每檔的
收盤位置固定為 `(close-low)/(high-low)`；小於或等於 0.20 計為弱勢收盤，最後除以當日合格證券數
形成 `weak_close_share`。每日需至少 500 檔合格證券；資料混合上市、上櫃、興櫃與 TDR，不使用
目前成分股名單回填歷史身分。精確每日定稿時間為 `UNKNOWN`，訊號只能從下一交易日使用。
Artifact 固定只供本機 Research 與淘汰，不得授予 Signal、Paper、Risk、Broker、Automation、
部署或 Live 權限。

FinMind 外資與投信同向家數廣度保存於：

`workspace/data/market/finmind/TaiwanStockInstitutionalAgreementBreadth/TAIWAN-FOREIGN-TRUST-AGREEMENT-BREADTH/`

`foreign-trust-agreement-breadth-four-digit` 只保留同一四碼證券同時具有 `Foreign_Investor` 與
`Investment_Trust` 的資料；兩者 `buy-sell` 同為正才算共同買進，同為負才算共同賣出，缺少任一身分、
意見不同或任一方淨額為零都不進入方向分母。若某日共同買進與共同賣出家數都為零，該日會被省略為
不可用觀察，策略當日沒有廣度訊號而保持現金，不得把 0/0 當成中性值。資料仍是混合市場、歷史修訂風險仍存在，精確每日定稿
時間為 `UNKNOWN`。Artifact 固定只供 Research，不能授予 Signal、Paper、Risk、Broker、Automation、
部署或 Live 權限。

FinMind 外資與投信分歧家數保存於：

`workspace/data/market/finmind/TaiwanStockInstitutionalDisagreementBreadth/TAIWAN-FOREIGN-TRUST-DISAGREEMENT-BREADTH/`

`foreign-trust-disagreement-breadth-four-digit` 只接受同一四碼證券同日同時具有 `Foreign_Investor`
與 `Investment_Trust`，且兩者 `buy-sell` 都不為零的資料。同方向計入 `agreement_stocks`，相反方向
計入 `disagreement_stocks`；分歧家數嚴格大於同向家數時，`disagreement_state=true`。缺少任一身分、
任一方淨額為零、非四碼證券都不進入分母；同一股票與法人身分重複時整日拒絕。資料只能從下一交易日
使用，仍是混合市場且歷史可能經 Provider 修訂。Artifact 固定只供 Research，不授予 Signal、Paper、
Risk、Broker、Automation、部署或 Live 權限。

FinMind 外資與投信同向收盤價換算淨額保存於：

`workspace/data/market/finmind/TaiwanStockInstitutionalAgreementCloseValue/TAIWAN-FOREIGN-TRUST-AGREEMENT-CLOSE-VALUE/`

`foreign-trust-agreement-close-value-four-digit` 同日讀取 Sponsor 的法人買賣股數與全市場日價格。
只保留同一四碼證券同時具有 `Foreign_Investor` 與 `Investment_Trust` 且兩者淨股數同方向的股票，
以兩者淨股數合計乘同日 `close`，形成正負的收盤價換算值。這不是法人實際成交金額；任一已形成
同方向共識的股票缺少有效收盤價時，整日拒絕，不以缺漏後的低估值繼續。資料只能從下一交易日使用，
固定 `research_only=true`、`qualification_eligible=false`，不能授予 Signal、Paper、Risk、Broker、
Automation、部署或 Live 權限。

FinMind 全市場融資金額保存於：

`workspace/data/market/finmind/TaiwanStockTotalMarginPurchaseShortSale/TAIWAN-TOTAL-MARGIN-PURCHASE-MONEY/`

`total-margin-purchase-money` 只保留 `TaiwanStockTotalMarginPurchaseShortSale` 中每個日期唯一的
`MarginPurchaseMoney`。`TodayBalance`、`YesBalance`、`buy`、`sell` 與 `Return` 必須是非負整數。
逐日保存 `TodayBalance - (YesBalance + buy - sell - Return)` 的差額；只接受絕對值不超過
新台幣 2,000 元的 provider 歷史尾差，超過即整批拒絕。昨日餘額非正或日期重複也整批拒絕。
日增幅固定為 `(TodayBalance - YesBalance) / YesBalance`，只能從下一個
交易日使用。Artifact 固定 `research_only=true`、`qualification_eligible=false`，不能授予 Signal、
Paper、Risk、Broker、Automation、部署或 Live 權限。

FinMind 全台四碼證券下跌成交金額占比保存於：

`workspace/data/market/finmind/TaiwanStockPriceDirectionalTurnover/TAIWAN-DOWN-TURNOVER-SHARE/`

`down-turnover-share-four-digit` 逐日讀取 Sponsor `TaiwanStockPrice` 全市場資料，只保留代碼符合
`^[1-9][0-9]{3}$` 的證券。`spread > 0` 的 `Trading_money` 加總為上漲成交金額，`spread < 0`
加總為下跌成交金額；平盤成交金額另外保存但不進入方向分母。訊號固定為
`下跌成交金額 / (上漲成交金額 + 下跌成交金額)`，方向證券不足 100 檔或分母為零時整日拒絕。
資料混合上市、上櫃、興櫃與 TDR，精確每日定稿時間為 `UNKNOWN`，只能從下一交易日使用。
Artifact 固定只供本機 Research 與淘汰，不得授予 Signal、Paper、Risk、Broker、Automation、部署或 Live 權限。

FinMind 全台四碼證券前十大成交金額集中度保存於：

`workspace/data/market/finmind/TaiwanStockPriceTurnoverConcentration/TAIWAN-TOP10-TURNOVER-CONCENTRATION/`

`top10-turnover-concentration-four-digit` 逐日讀取 Sponsor `TaiwanStockPrice` 全市場資料，只保留代碼符合
`^[1-9][0-9]{3}$` 的證券。總成交金額使用所有非負 `Trading_money`；前十大分子固定為正成交金額
最大的十檔，訊號為前十大成交金額除以總成交金額。每日必須至少有 100 檔正成交金額證券，並另外
保存 HHI 作健全性診斷。資料混合上市、上櫃、興櫃與 TDR，精確每日定稿時間為 `UNKNOWN`，只能從
下一交易日使用。Artifact 固定只供本機 Research 與淘汰，不得授予 Signal、Paper、Risk、Broker、
Automation、部署或 Live 權限。

FinMind 全台四碼證券當沖參與廣度保存於：

`workspace/data/market/finmind/TaiwanStockDayTradingBreadth/TAIWAN-DAY-TRADING-BREADTH/`

`day-trading-breadth-four-digit` 逐日讀取 Sponsor `TaiwanStockDayTrading`，只保留代碼符合
`^[1-9][0-9]{3}$` 且當日 `Volume`、`BuyAmount`、`SellAmount` 均為正的證券。分子是有當沖活動的
四碼證券家數；分母沿用同日
已封存 `TAIWAN-TOP10-TURNOVER-CONCENTRATION` 的正成交金額四碼證券家數。訊號固定為分子除以分母，
兩者必須是同一日期、分子不得大於分母。資料混合上市、上櫃、興櫃與 TDR，精確每日定稿時間為
`UNKNOWN`，只能從下一交易日使用。Artifact 固定只供本機 Research 與淘汰，不得授予 Signal、
Paper、Risk、Broker、Automation、部署或 Live 權限。

FinMind 全台四碼證券借券賣出壓力保存於：

`workspace/data/market/finmind/TaiwanDailyShortSaleBalances/TAIWAN-SBL-SHORT-PRESSURE/`

`sbl-short-pressure-four-digit` 逐日讀取 Sponsor `TaiwanDailyShortSaleBalances` 全市場資料，只保留代碼符合
`^[1-9][0-9]{3}$` 的證券。訊號只使用 `SBLShortSales*` 欄位，所有 `MarginShortSales*` 融券欄位與
可能含特殊值的前日餘額都不得進入訊號。當日淨變化固定為借券賣出股數減還券股數，再加調整數與
有正負號的庫存異動；市場壓力為全市場當日淨變化除以當日借券賣出餘額。每日至少要有 100 檔合格
證券。加總餘額為零的日期會保留為 `unavailable_zero_balance` 診斷列，固定沒有訊號、不進門檻也不交易；
長區間會按月建立不可變 Snapshot，失敗後重跑會沿用已完成的月份，
避免重複消耗 Provider 額度。資料只能從下一交易日使用，固定只供本機 Research 與淘汰，不得授予
Signal、Paper、Risk、Broker、Automation、部署或 Live 權限。

FinMind 全台四碼證券融券回補廣度保存於：

`workspace/data/market/finmind/TaiwanDailyShortSaleBalances/TAIWAN-MARGIN-SHORT-COVERING-BREADTH/`

`margin-short-covering-breadth-four-digit` 逐日讀取 Sponsor `TaiwanDailyShortSaleBalances`，只保留代碼
符合 `^[1-9][0-9]{3}$` 的證券，且訊號只使用 `MarginShortSalesShortSales` 與
`MarginShortSalesShortCovering`。個股回補量大於新融券量時算一檔回補；反之算一檔新增放空；兩者相等
不進入方向分母。回補廣度固定為回補家數除以回補與新增放空家數，每日至少要有 100 檔方向不為零的
活躍證券。所有 `SBLShortSales*` 借券欄位都不得進入訊號。長區間按月建立不可變、可續傳 Snapshot；
資料只能從下一交易日使用，精確每日定稿時間為 `UNKNOWN`，固定只供本機 Research 與淘汰，不得授予
Signal、Paper、Risk、Broker、Automation、部署或 Live 權限。

FinMind 槓桿／反向 ETF 成交注意力保存於：

`workspace/data/market/finmind/TaiwanStockPriceLeveragedInverseEtfAttention/TAIWAN-LEVERAGED-INVERSE-ETF-ATTENTION/`

`leveraged-inverse-etf-attention` 只讀取 Sponsor `TaiwanStockPrice` 的 `00631L` 與 `00632R`，
每天兩檔都必須存在且 `Trading_money` 為正整數。訊號資料固定為 00631L 成交金額除以兩檔
成交金額合計；這只代表交易注意力，不是 ETF 申購贖回或資金淨流入。長區間按月建立不可變、
可續傳 Snapshot，只能從下一交易日使用，固定只供本機 Research 與淘汰，不授予 Signal、Paper、
Risk、Broker、Automation、部署或 Live 權限。

FinMind 全台四碼證券大戶持股比例保存於：

`workspace/data/market/finmind/TaiwanStockHoldingSharesPerLargeHolderShare/TAIWAN-FOUR-DIGIT-LARGE-HOLDER-SHARE/`

`large-holder-share-four-digit` 每次只接受一個日期，以 Sponsor
`TaiwanStockHoldingSharesPer` 的全市場模式取得股東持股分級表，只保留代碼符合
`^[1-9][0-9]{3}$` 的證券。因 Provider 將 200,001 至 400,000 股放在同一級距，資料契約不假裝
能辨識剛好 400,000 股；大戶比例固定加總下限大於 400,000 股的級距。每檔證券必須有唯一
`total` 列；Provider 的 `差異數調整（說明4）` 可用有正負號的比例把普通級距對回 100%，但這個
調整值永遠不進入大戶比例。調整後仍無法對回約 100%，或日期、欄位、級距、重複列、數值不合法，
即整批拒絕。
精確更新時間為 `UNKNOWN`，為避免偷看到尚未公開的資料，觀察日期後至少隔兩個日曆日，才可由
下一個完整 TX 交易觀察使用。資料仍混合上市、上櫃、興櫃與 TDR，且不得用目前股票清單回填
歷史市場別。Artifact 固定只供本機 Research 與淘汰，不得授予 Signal、Paper、Risk、Broker、
Automation、部署或 Live 權限。

FinMind 全台四碼外資買賣家數廣度保存於：

`workspace/data/market/finmind/TaiwanStockInstitutionalInvestorsBuySellBreadth/TAIWAN-FOREIGN-BUY-BREADTH/`

`foreign-buy-breadth-four-digit` 對每個指定日期使用 Sponsor 的
`TaiwanStockInstitutionalInvestorsBuySell` 全市場模式，只保留代碼符合
`^[1-9][0-9]{3}$` 且 `name=Foreign_Investor` 的列。每檔 `buy-sell > 0` 計為外資淨買超家數，
`buy-sell < 0` 計為外資淨賣超家數，等於零不進入廣度分母；其他法人與
`Foreign_Dealer_Self` 不得混入。資料仍混合上市、上櫃、興櫃與 TDR，且不得用目前股票清單
回填歷史市場別。FinMind 歷史回應可能包含後續修訂，精確每日最終定稿時間為 `UNKNOWN`；
Artifact 固定 `research_only=true`、`qualification_eligible=false`，只能從下一交易日使用，
不得授予 Signal、Paper、Risk、Broker、Automation、部署或 Live 權限。

Shioaji 歷史分鐘資料保存於：

`workspace/data/market/shioaji/FuturesKbars1m/<TX|TMF>/`

夜盤使用同一入口的 `--session night`，保存在
`workspace/data/market/shioaji/FuturesKbars1m/night/<TX|TMF>/`。
此入口的夜盤日期是 15:00 開始的曆日，Manifest 明示
`date_kind=session_open_calendar_date`；它不是 FinMind 的交易所歸屬日期。
每次最多 29 個起始日期，行情請求包含最後日期的次日早上。
R1 必須具有 840 根 15:01 至次日 05:00 的完整連續分鐘標記；不補造缺根，
R2 只記錄換月觀察，失敗不冒充可用資料，也不阻塞完整 R1。
歷史成交模型須另行聲明分鐘標記與送單時間的對應假設，不能把標記直接當成交保證。

FinMind 逐筆衍生的日盤分鐘資料保存於：

`workspace/data/market/finmind/FuturesKbars1mFromTick/<TX|TMF>/`

`futures-kbars-from-tick` 以 FinMind `TaiwanFuturesTick` 每個交易日一次請求的全部逐筆，決定性地算出
與 `FuturesKbars1m` 同形狀的日盤分鐘棒（方案 `workspace/plans/2026-10-30-finmind-tick-minute-bars.md`）：
只取 08:45:00 至 13:45:00 的六碼單月契約逐筆，排除價差契約與夜盤；近月是當日有成交、第三個星期三
不早於交易日的最小月份，次月是其後一個；到期日（第三個星期三）當天到期月只交易到 13:30，R1 用到期月
到 13:30 那根、13:31 起換成次月，R2 同樣在 13:31 換成再下一個月（與 Shioaji R1／R2 在 2026-10-21 的
行為逐根相同；當天各列的 `contract_date` 會在 13:31 改變）；分鐘標記是「分鐘結束」（08:45:xx 歸 08:46），13:45:00 的收盤撮合歸入 13:45
那根；OHLC 取該分鐘首、高、低、末筆價；FinMind 逐筆 `volume` 是買賣雙邊計數，所以 `volume` 為逐筆量
加總除以 2、`amount` 為 Σ價×量除以 2，才等於 Shioaji 的口數（`derivation.volume_basis` 明示；2026-10
重疊比對見 `workspace/research/cycles/research-20261030-bull-bear-day-candidates/data/finmind-tick-minute-bars-validation.yaml`）。列仍用 `TXFR1`／`TXFR2`（`TMFR1`／`TMFR2`）
當近月／次月的角色標籤，另附實際 `contract_date` 與 `tick_count`；`source=finmind`、
`dataset=FuturesKbars1mFromTick`，不冒充 Shioaji。近月必須恰好 300 根 08:46–13:45，否則整日列入
`excluded_signal_dates`、不補值；次月只做 roll observation。不保存逐筆原始資料。每批最多 14 個日曆日，
逐日請求、請求間停 1 秒，429／逾時退避最多 3 次，任一日失敗整批不寫。Manifest 固定
`research_only=true`、`qualification_eligible=false`；它只是探索證據，Risk CLI 不接受，
暫定准入的凍結重跑仍須 Shioaji 來源或另一次 Owner 決定。`data status --dataset` 回報兩個分鐘資料集的
完整日覆蓋與排除日。

`--session night`（方案 `workspace/plans/2026-10-31-finmind-tick-night-minute-bars.md`）建同一資料集的夜盤，保存於
`workspace/data/market/finmind/FuturesKbars1mFromTick/night/<TX|TMF>/`，`date_kind=session_open_calendar_date`：
夜盤日期是 15:00 開盤那天，涵蓋到隔日 05:00。逐筆依時間戳歸入夜盤，不依 FinMind 的請求日期；每個夜盤會請求
開盤日、隔一個日曆日與下一交易日（批內共用、不重複請求）。同一夜盤分在兩個請求日期（例如午夜前後）時合併；兩個請求時間重疊的部分逐筆必須完全相同、只留一份，不同就整批拒絕（`night_tick_source_ambiguous`）。
近月是第三個星期三晚於開盤日的最小月份（到期日當晚已是次月），沒有盤中換月；05:00:00 的撮合歸入 05:00 那根，
完整夜盤是 840 根 15:01–05:00。依 Owner 2026-10-31 決定，近月一夜最多 60 分鐘沒有成交時（17:11 由 10 分鐘放寬），用前一根收盤補開高低收、量與金額記 0、列標 `filled_from_previous_close: true`，Manifest 的 `contract_coverage.<R1>.dates.<date>.filled_bar_count`、`contract_dates.<date>.filled_minutes` 與回傳的 `filled_minutes` 揭露；15:01 第一根沒有成交或缺超過 60 分鐘就整夜排除（`incomplete_session`）；沒有任何逐筆記為 `no_session`。
每個完整夜盤的近月開高低收必須等於 FinMind `TaiwanFuturesDaily` 同契約的 `after_market` 列（日期為開盤日或
下一交易日），否則整夜排除（`daily_mismatch`）；日線列還沒有時記為 `validation_unavailable`。量的對應寫在
`contract_dates.<date>.validation`，回傳 `volume_mismatch_dates`。夜盤每批最多 92 個日曆日：逐個請求日期串流處理，只保留還沒建完的夜盤逐筆。其餘規則與日盤相同，同樣只是探索證據。

官方美國日收盤資料保存於：

`workspace/data/market/official/GlobalDailyClose/US-RISK/`

FinMind 外資期貨與選擇權部位資料保存於：

`workspace/data/market/finmind/InstitutionalDerivatives/TX-INSTITUTIONAL/`

FinMind 自營商期貨與選擇權部位資料保存於：

`workspace/data/market/finmind/InstitutionalDerivatives/TX-DEALER-HEDGING/`

期交所大額交易人未沖銷部位資料保存於：

`workspace/data/market/taifex/LargeTraderOpenInterest/TX-LARGE-TRADER/`

期交所市場整體 TXO Put/Call 總量資料保存於：

`workspace/data/market/taifex/PutCallRatio/TXO-PUT-CALL/`

證交所股票市場漲跌家數資料保存於：

`workspace/data/market/twse/MarketBreadth/TWSE-BREADTH/`

`market-breadth` 逐日讀取證交所官方 MI_INDEX 報表，只接受「漲跌證券數合計」中的「股票」欄，
不混入權證、ETF 或其他證券。日期、表格欄位、列名或漲跌家數分母不完整即拒絕；休市日則略過。
資料在該日收盤完成後才形成，因此一律從下一個交易日開始使用。每次同步產生不可變 JSONL、
Manifest 與 SHA-256，固定 `research_only=true`、`qualification_eligible=false`，沒有 Order、Paper、
Risk、Broker 或 Live 副作用。由於官方網站會限制大量逐日請求，同步會在月界內每最多七個
日曆日建立一個可續傳的不可變分段；重跑會核對並重用已完成分段，不覆寫、不把未完成分段交給回測。

證交所電子與金融保險類報酬指數保存於：

`workspace/data/market/twse/TwseSectorTotalReturn/TWSE-ELECTRONIC-FINANCIAL-TOTAL-RETURN/`

`sector-total-return` 按月讀取證交所官方 `EFTRI` 報表，只保存「電子類報酬指數」與「金融保險類報酬指數」。
使用報酬指數是為了納入股息，避免金融股除息被誤判成類股轉弱。日期使用民國年官方欄位正規化；欄位、
日期、重複列或非正指數值不符即拒絕。資料只可從下一交易日使用，Snapshot 固定不可變、
`research_only=true`、`qualification_eligible=false`，不支援 Signal、Paper、Risk、Broker、Automation、
部署或 Live。

FinMind 的上市加權與櫃買含息指數配對資料保存於：

`workspace/data/market/finmind/TaiwanStockTotalReturnIndex/TAIWAN-TAIEX-TPEX-TOTAL-RETURN-RELATIVE/`

`taiex-price-index` 只接受 `TAIEX-PRICE-INDEX`：FinMind `TaiwanStockPrice` 的 `TAIEX` 列（加權指數**價格指數**，不是報酬指數），欄位 open／high／low／close（provider 的 max／min 改名），收盤時間 13:30；`decision_usable_from: same_day_after_close`、`research_only: true`、`qualification_eligible: false`。存放 `workspace/data/market/finmind/TaiwanStockPrice/TAIEX-PRICE-INDEX/`，供期現價差研究（研究批次 6 B1）使用。

`taiex-tpex-total-return-relative` 只接受 `TaiwanStockTotalReturnIndex` 的 `TAIEX` 與 `TPEx`。
兩個系列必須在每個日期成對、值為正且不可重複，否則整批拒絕；只保存兩個含息指數，不保存或產生
投資訊號。資料固定只能從下一交易日使用，歷史值可能包含 Provider 後來修訂，因此 Snapshot 只供
本機 Research 與淘汰，`qualification_eligible=false`。任何準備升級的候選仍須在 Paper 主機的 Development
環境依相同凍結資料契約重跑；此能力沒有 Paper、Risk、Broker、Automation、部署或 Live 效果。

FinMind 八大公股行庫全市場買賣合計保存於：

`workspace/data/market/finmind/TaiwanStockGovernmentBankBuySellSupport/TAIWAN-GOVERNMENT-BANK-BUY-SELL-SUPPORT/`

`government-bank-buy-sell-support` 依 FinMind Sponsor `TaiwanStockGovernmentBankBuySell`
一次查詢一個平日，並對 Provider 當日回傳的全部證券與行庫列直接加總，不以目前成分名單回填或篩選。
每日保存買進／賣出／淨買超金額與股數、原始列數、證券數及行庫數；同一
`date + stock_id + bank_name` 重複或任何買賣欄位為負數時整日拒絕。空白平日會明列於 Manifest；
官方文件已知缺漏日為 2023-01-11、2023-03-16、2023-04-06、2023-10-25、2025-03-26，
只有這些日期可在 Coverage 視為現金，其他必要 TX 交易日缺漏必須拒絕。訊號只能從下一交易日使用，
歷史仍可能經 Provider 修訂。Artifact 固定 `research_only=true`、`qualification_eligible=false`，
不得授予 Signal、Paper、Risk、Broker、Automation、部署或 Live 權限。

FinMind 市值窄幅領漲資料保存於：

`workspace/data/market/finmind/TaiwanStockMarketCapLeadership/TAIWAN-MARKET-CAP-NARROW-LEADERSHIP/`

`market-cap-narrow-leadership` 每個平日分別讀取 `TaiwanStockPrice` 與 Sponsor
`TaiwanStockMarketValue`，只保留同日可配對的四碼證券。每檔報酬固定為 `close / open - 1`，
並保存當日市值加權報酬與所有合格證券報酬中位數；至少須有 500 檔，代碼、日期、價格、市值或
重複列不合法時拒絕。它不使用目前成分名單，也不以後來市值回填歷史。空白平日明列於 Manifest，
必要 TX 交易日缺漏時 Coverage 拒絕。資料只能從下一交易日使用，歷史可能經 Provider 修訂；
Snapshot 固定 `research_only=true`、`qualification_eligible=false`，不得授予 Signal、Paper、Risk、
Broker、Automation、部署或 Live 權限。

`put-call-ratio` 只讀取期交所已合併月選與週選的官方市場總量。程式固定以賣權總量除以買權總量重新計算成交量比與未平倉量比，並核對官方四捨五入比例；分母為零、欄位不完整或同日資料衝突即拒絕。每次同步產生 immutable JSONL、Manifest、來源 URL 與 SHA-256，且沒有帳戶、Order、Paper 或 Live 副作用。官方歷史檔只有交易日期，逐日公布時間為 `UNKNOWN`；因此資料只可作探索回測，`qualification_eligible=false`，不得直接升級策略或進 Paper。

`large-trader-open-interest` 是研究與回測專用的唯讀能力。它直接讀取期交所 TX 期貨與 TXO 選擇權官方下載，固定使用「所有契約」口徑，並將前十大交易人與特定法人中的前十大交易人分開保存。每個完整報告日必須同時具有期貨、買權與賣權兩種身分範圍共六個觀察；缺任一項或出現衝突即拒絕，不補值。官方下載每次最多三個日曆月，因此 CLI 會自動分段後合併為單一不可變 Snapshot。資料只能從報告日後的下一個交易日開始使用，不查帳戶，也沒有 Order、Paper 或 Live 副作用。未來每日決策前能否穩定取得最新報告仍為 `UNKNOWN`。

`institutional-derivatives` 是研究與回測專用的唯讀能力。`TX-INSTITUTIONAL` 只接受外資，
`TX-DEALER-HEDGING` 只接受自營商；每個完整交易日都必須同時具有 TX 期貨、TXO 買權與
TXO 賣權三個觀察。缺任一項、身分重複或欄位無法正規化即拒絕，不補值。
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
- `opening-window --through HH:MM` 讀取當日指定契約從 08:46 到 `--through`（最晚 09:15）的每一根已完成一分鐘 K 棒，K 棒以結束時間標記（與研究用分鐘資料相同），只在最後一根標記後一分鐘起可用（D1 用 `--through 09:00`，09:01 讀）。更晚的 K 棒一律忽略；缺任何一根、同一分鐘兩根不同 K 棒、OHLC 無效或不是當天日期都拒絕。不做趨勢判斷、不查帳戶、沒有委託效果。 未預期的失敗回 `internal_error`（exit 6），`details` 只帶 `failure_stage`（`context`、`session_login`、`contract_lookup`、`kbars_request`、`contract_info`、`window_build`）與例外類別名稱 `exception_type`，不帶 SDK 訊息。
- 數值`ts`預設依 Shioaji 文件作 Unix timestamp 解析。只有標準解析結果恰好快本機八小時、且將同一數值視為台北牆上時間後仍在既有新鮮度範圍時，才標記`source_timestamp.normalization=taipei_wall_clock_epoch_repaired`；其他未來時間或過期資料仍拒絕，絕不無條件減八小時。
- 資料超過`--max-age-seconds`、時間晚於本機超過5秒、契約不符或價格無效時，以非零Exit Code保留異常Artifact並阻斷後續標價。
- 輸出只能位於`workspace/data/market/realtime/`且不可覆寫。即時行情不代表Market Regime、Signal、Portfolio Decision或Risk Approval。

### 行情服務（`serve`）

`quote`、`opening-window` 每呼叫一次就登入永豐一次。永豐對同一個人限制 5 條連線、每天 1000 次登入，額度和 Owner 其他程式共用，所以每分鐘都要報價的策略 bot（`tools/bot`）不直接呼叫這兩個命令，改問這個常駐服務。`serve` 是同一個 Market Tool、同一個唯讀行情 Session，只是一個行程持有一條連線、經 Unix socket 回答固定的五種請求。它不查帳戶、不訂閱帳戶的委託與成交回報、不下單，也不寫任何 Artifact。第四種（`session-evidence`，當天收完的日盤一分鐘 K 棒）是 Owner 2026-11-17 決定加的（`workspace/decisions/2026-11-17-bot-data-sync.md`），由 Paper 主機的資料工作（`aiql-agent-paper bot-data run`）在收盤後問。bot 的程式不送這種請求，但服務不分辨請求是誰送的：連得到這個 socket 的程式都能問，共用下面同一組每日次數。第五種（`opening-window-watch`，開盤前預約當天的開盤區間）是 Owner 2026-11-18 決定加的（`workspace/decisions/2026-11-18-opening-window-from-ticks.md`）：服務的開盤區間不向永豐查歷史 K 棒，而是在開盤前訂閱那個契約的逐筆成交（市場行情，走同一條連線，不是另一條），自己組出一分鐘 K 棒。再加一種請求是另一個 Owner 決定。

啟動：Context 必須批准 `sinopac_shioaji` 的 `production_market_data` 唯讀登入（與 `quote` 相同）；Shioaji 金鑰由環境提供，缺少時不開 socket 直接以 `secret_unavailable` 結束。`--check` 只驗證 Context 與參數並回報設定，不登入、不開 socket。`--socket`、`--state-dir`、`--restart-when-changed` 必須是絕對路徑；socket 權限固定 `0660`，`--socket-gid` 指定群組。

登入永豐另外要 Context 記下 Owner 其他程式佔用的連線數：`shioaji_connection_budget.owner_other_programs` 是不小於 0 的整數、`owner_confirmation` 是記錄 Owner 回覆的 `workspace/decisions/<檔名>.md`，而且這個數字加上 Host Broker gateway 的 2 條與本服務的 1 條不超過永豐的 5 條。缺任何一項時服務照常啟動、照常回答 `status`（`login_approved` 是 `false`），但不登入，`quote`、`opening-window` 與 `session-evidence` 一律回 `market_login_not_approved`。`--check` 的輸出與服務結束時的 `serve` envelope 都帶 `login_approved` 與 `shioaji_connections`（上限、gateway 與本服務各算幾條、Context 記的數字與 Decision）；執行中由 `status` 與啟動時 stderr 的 `listening` 事件回報 `login_approved`。

請求是一行 JSON，欄位必須剛好是下列其中一種，多一個、少一個或值不合都在碰到 Session 之前拒絕：

```
{"schema_version":1,"command":"quote","product":"TX|TMF","delivery_month":"YYYYMM","max_age_seconds":1-300}
{"schema_version":1,"command":"opening-window-watch","product":"TX|TMF","delivery_month":"YYYYMM","date":"YYYY-MM-DD","through":"HH:MM"}
{"schema_version":1,"command":"opening-window","product":"TX|TMF","delivery_month":"YYYYMM","date":"YYYY-MM-DD","through":"HH:MM"}
{"schema_version":1,"command":"session-evidence","product":"TX|TMF","date":"YYYY-MM-DD","near_month":"YYYYMM","next_month":"YYYYMM"}
{"schema_version":1,"command":"status"}
```

請求只指定商品與交割月份（`session-evidence` 是近月與次月兩個月份，次月必須晚於近月），不能指定契約代碼、輸出路徑、重試次數或其他命令；服務每個台北日期查一次該月份唯一的明確到期契約（排除 `R1`／`R2`），再交給 `quote`、`session-evidence` 原本的程式照 CLI 的規則重新驗證（`session-evidence` 固定只試一次、不接受歷史演練）。回應是一行 Market Tool envelope：這兩種的 `data` 和 CLI 相同，只有 `artifact` 是 `null`；`opening-window` 的 `data` 欄位和 CLI 相同（`artifact` 是 `null`），K 棒是服務用逐筆成交組的，所以另外帶 `bars_basis: realtime_trades`、`trade_count` 與 `pushes_before_open`（開盤前收到的推送筆數，多半是試撮；是「開盤前訂閱已經通了」的證據，0 不擋回答），`timestamp_normalization` 是 `exchange_trade_time_minute_end`；`opening-window-watch` 回 `watching: true` 與請求的四個欄位；`status` 以 `serve-status` 回報連線是否開著、Context 准不准登入（`login_approved`）、今天登入次數與上限、已回答與失敗的請求數、最後一個錯誤碼，以及那一次失敗的請求種類、步驟與例外類別名稱（`last_error_command`、`last_error_stage`、`last_error_exception`；沒有就是空字串），以及今天預約的開盤區間收得如何（`opening_window_watch`：`none`、`collecting`、`complete`、`incomplete`、`lost`）與它和永豐自己的 K 棒比對的結果（`opening_window_check`：`not_compared`、`match`、`mismatch`；`opening_window_check_differing_bars` 是價格不同的根數；`opening_window_check_signal_prices` 是第一根開盤與最後一根收盤是否一致，沒比到是空字串；比對結果另外寫進狀態資料夾的 `opening-window-check.json`，同一天服務重啟（例如換版）後照樣回報，隔天不算）。一條連線只回答一個請求。

對永豐的用量上限（都由服務自己執行，不靠呼叫端）：

- 有請求才登入；閒置 `--idle-seconds`（預設 600 秒）登出；一個 Session 最長 8 小時，跨台北日期一律登出。
- 每個台北日期最多登入 `--daily-login-limit` 次（預設 40）。次數在登入前先寫入 `<state-dir>/logins.json`，重啟不會歸零；寫不進去就不登入。
- 登入失敗或 Session 被換掉之後，下一次登入先等 30 秒，連續失敗每次加倍，最長 600 秒。`session-evidence` 請求造成的那一次照樣讓下一次登入先等，但不算進連續失敗的次數：它在下午沒有其他請求的時段一連失敗幾次，不會讓 bot 在夜盤開盤後自己重新登入時等得更久。
- 每分鐘最多受理 30 個要向永豐查的請求（超過回 `market_service_busy`）；同一個報價請求 2 秒內重複詢問直接回上一筆，不算在內。
- 開盤區間（預約與取回）只接受當前台北日期，`through` 只接受 `08:46` 到 `09:15`。
  - 預約（`opening-window-watch`）只在 08:30 到 08:44 之間受理（其他時間回 `opening_window_watch_closed`）：太晚訂閱可能漏掉開盤那一筆，而區間的第一個價就是它。服務登入（已登入就沿用）、訂閱那個月份唯一的明確到期契約的逐筆成交。看的是訂閱完成的時間，不是請求送到的時間：登入或查契約拖到開盤前 30 秒內才訂閱好，服務就退訂並回 `opening_window_watch_late`，那一次不算預約到。已經預約過的區間再問一次直接回「已經在收」，任何時間都一樣，不再問永豐；那個區間已經不可信時，再問回的是 `opening_window_watch_lost`，不重新訂閱（開盤那一筆拿不回來）。同時最多 2 個區間，同一個契約當天只收一個區間（都是 `opening_window_watch_limit`）；預約失敗一天最多再試到 12 次（`opening_window_watch_attempts_exhausted`）。
  - 有預約時，連線從預約起到區間最後一根之後 120 秒不做閒置登出。退訂不看時鐘到了沒有：成交是照順序推送的，所以收到一筆成交時間在區間結束（含）之後的成交，才知道區間裡的都到了，再多留 5 秒才退訂（這 5 秒內若又來一筆區間內的成交，表示推送順序亂了，那個區間不可信）；一直沒收到，區間結束後 60 秒退訂。
  - 組法：成交時間在 [08:45:00, 最後一根的標記時間) 之內、不是試撮（`simtrade`）的每一筆，歸到下一個整分鐘結束的那一根（08:45:00.000 那一筆是標 `08:46` 那一根的開盤），和永豐一分鐘 K 棒同一種標法。開高低收是那一分鐘的第一、最高、最低、最後一筆的價，量與金額是加總。
  - 取回（`opening-window`）不向永豐查任何東西：最後一根標記後一分鐘起回答，成功一次後當天都回同一份。沒在開盤前預約回 `opening_window_not_watched`；在收到區間結束之後的那一筆成交以前，連線結束、SDK 回報斷線或重新連線（斷線期間的成交不會補送）、收到讀不懂的成交，或連續超過 30 秒沒有任何成交（開盤這 15 分鐘 TX 近月不會這麼久沒成交，這麼久沒有就當成推送斷了），回 `opening_window_watch_lost`（`details.reason`：`session_closed`、`stream_down`、`tick_invalid`、`trade_gap`、`trade_out_of_order`；別的日期的成交、讀不懂的成交都算 `tick_invalid`，不能拿來當「區間結束了」的依據）；到了時間還沒收到區間結束之後的成交回 `opening_window_end_not_seen`（之後收到就能回答）；某一分鐘沒有成交回 `opening_window_bar_missing`；太早回 `opening_window_incomplete`。這幾種都不會改用歷史 K 棒查詢或別的資料補，服務在收的期間重啟也一樣是那一天沒有。
  - 收盤後服務回答同一天、同一商品的 `session-evidence` 時，順手把其中同一月份 08:46 到 `through` 的幾根和早上組的比對（只比開高低收），結果放在 `status` 的 `opening_window_check` 幾個欄位並在 stderr 記一行 `opening_window_check`。沒有那一份、月份不同或服務重啟過就是 `not_compared`。
- 日盤 K 棒（`session-evidence`）只接受當前台北日期，而且只在台北 13:45（日盤收盤）到 14:55（夜盤開盤前）之間向永豐問；一次請求是近月與次月各一次整天的 K 棒查詢，佔住唯一的 Session 最久約一分鐘。同一個請求當天成功一次後都回同一份（過了 14:55 也照回）；在那之前同一個請求最多向永豐問 3 次，所有日盤 K 棒請求合計一天最多 6 次，次數同樣只記在記憶體。向永豐的查詢逾時或斷線時，服務以 `market_data_service_error` 回報並登出，下一個請求重新登入（CLI 與 Host Broker gateway 走的 `session-evidence` 不變，仍回 `day_session_evidence_unavailable`）。
- 連續 3 次拿不到 Snapshot（`quote_unavailable`）就登出，下一個請求重新登入。
- 向永豐的一次呼叫（含登出）120 秒沒有回來，行程直接結束，由 supervisor 重啟；stderr 只留各執行緒停在哪個檔案哪一行。
- `--restart-when-changed` 指向的不是這份程式所在的 release 時（換版；啟動當下就已經不是也算），服務登出後正常結束，讓 supervisor 以新版程式重啟。
- 每天台北 06:00（夜盤收盤後、日盤開盤前）服務登出後正常結束，由 supervisor 重啟成新的行程，SDK 佔用的記憶體與它的 log 不會一直累積。手上的請求先回答完才結束。沒有 supervisor 時它就是在 06:00 停下來。

服務自己的錯誤碼：`request_invalid`、`request_command_not_allowed`、`opening_window_date_not_current`、`session_evidence_date_not_current`（exit 語意同 `2`）、`market_login_not_approved`、`market_login_limit_reached`（`5`）、`market_login_backoff`、`market_service_busy`、`opening_window_watch_closed`、`opening_window_watch_limit`、`opening_window_watch_attempts_exhausted`、`opening_window_watch_late`、`session_evidence_window_closed`、`session_evidence_attempts_exhausted`、`market_service_response_invalid`、`internal_error`（`6`）、`market_login_count_unwritable`（`3`）、`opening_window_not_watched`、`opening_window_watch_lost`、`opening_window_incomplete`、`opening_window_end_not_seen`、`opening_window_bar_missing`（`4`）；其餘是 `quote`、`session-evidence` 原本的錯誤碼。只有 Market Tool 自己的錯誤會把錯誤碼與訊息交給呼叫端；其他例外（含 SDK 丟出來的）一律是 `internal_error`，只帶例外類別名稱，不帶 SDK 訊息。

副作用只有 `<state-dir>/logins.json`（日期與次數）與 `<state-dir>/opening-window-check.json`（當天開盤區間比對的三個欄位；寫不進去時刪掉舊檔並在 stderr 記 `opening_window_check_unsaved`）。stderr 每個事件一行 JSON（`listening`、`login`、`logout`、`login_failed`、`request_failed`、`opening_window_check`），只有事件名稱、次數與錯誤碼，沒有請求內容、行情或秘密；`request_failed` 在失敗帶有步驟名稱（`failure_stage`，例如日盤 K 棒停在 `kbars_request`）或例外類別名稱（`exception_type`）時一併記下，各只收一個單字。收到 SIGTERM、換版或到了每天的重啟時間，都先登出再結束，並以 `serve` envelope 回報 `stopped`（`terminated`／`release_changed`／`daily_restart`）。服務的報價同樣不代表 Market Regime、Signal、Portfolio Decision 或 Risk Approval。

## 完整日盤營運證據與延遲對帳

- `session-evidence`只在活動Context批准永豐正式行情唯讀登入時使用。它要求Agent先用
  `contracts`選定明確相鄰近月與次近月，不替Agent選約。
- 明確近月必須把 Shioaji 的 bar 起始或 bar 結束 timestamp 唯一正規化為08:45至13:44
  的 canonical bar 起始時間；接受完整300根，或邊界仍存在且只缺一個盤中未成交分鐘的299根。
  次月只接受同一 canonical 日盤範圍、相同正規化、時間唯一且嚴格遞增的實際成交K棒；
  同批凌晨夜盤資料不能形成第二種映射。重複、越界、兩個以上近月缺口或無法唯一判定
  起始／結束標記時仍拒絕。
- 次月為稀疏成交K棒時，其日盤成交量不得高於明確R1近月；相等時沿用既有順序選近月，
  完整次月維持原`front_series`語義。
  任一超出上述範圍的缺根、重複、時間映射不唯一、OHLCV無效、月份不相鄰或雜湊失敗
  即fail-closed。
- `--max-attempts`最多3次，只重試可能恢復的資料依賴錯誤；契約、Context或權限錯誤不重試。
  KBar 取數的 TimeoutError／ConnectionError 使用既有資料服務失敗碼進入重試；程式或
  未知例外仍拒絕。近月、次月、重試與等待共用100秒上限，單次取數最多30秒。
  失敗只保留固定 `failure_stage`／`exception_type`，不保存原始例外、帳號或堆疊；
  重試耗盡仍保留最後一筆去敏細節，未完整取得兩個契約不產生成功證據。
  這不等於Automation缺Start Ledger的排程重試。
- `--allow-historical-rehearsal`只接受最近七日內已完整收盤的日期，供 Paper timers 全數暫停時
  重現資料與 Signal 接線；正常營運仍只接受當前台北日期，歷史演練不建立交易權限。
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
`session-evidence`、`data reconcile`、`health`與`serve`都沒有委託效果；會保存證據的命令只能建立
不可變Artifact。`data sync`會新增不可變資料Snapshot與Manifest。`serve`不建立Artifact，只維護
自己的每日登入次數檔。

`market news` 在新聞來源 Tool 尚未建立前回傳能力不可用，不得自行網搜後假裝是 CLI 結果。
`option-daily` 只接受 `TXO-OPTION-DAILY`。它透過 FinMind Sponsor
`TaiwanOptionDaily` 讀取指定日期範圍的 TXO 選擇權鏈，驗證契約、履約價、買賣權、價格、成交量、
未平倉量、日期及重複識別後，只保存 `position` 日盤資料；`after_market` 不進入本研究產品。
契約日期接受月契約 `YYYYMM`、週三到期 `YYYYMMW1`–`W5`，以及期交所自 2025-06-27 推出的
週五到期 `YYYYMMF1`–`F5`；個別研究仍可再限定只使用月契約。
Snapshot 唯讀且不可變，只能供 Research／Backtest 使用，不提供 Signal、Paper、Risk、Broker 或
Live 權限。歷史回應可能包含後續修訂，因此本機資料不得當成 Qualification Evidence。

TXO 的本機研究資料唯一保存於 `workspace/data/market/research-history.duckdb`。`data sync` 會
以不可變 batch 寫入 DuckDB；相同觀察可重複匯入但不會增加唯一資料列，內容衝突會拒絕。`data status`
回報 batch 數、唯一資料列數與日期範圍。`data migrate` 是一次性的舊 JSONL 搬家命令，會先驗證
每個舊 Manifest／資料 SHA-256、批次完整性與唯一筆數，只有加上 `--delete-legacy` 且 parity 成功後，
才移除舊 JSONL、Manifest 與 `latest-index.json`。DuckDB 仍是研究用途，不是 Runtime SQLite，也不會
授予 Qualification、Paper、Risk、Broker 或 Live 權限；缺少 DuckDB 套件時請安裝
`tools/research-requirements.txt`。

`margin-maintenance-all` 只接受 `TAIWAN-MARGIN-MAINTENANCE-ALL`，每批最多 367 個日曆日。它以已驗證
TX 歷史取得台灣交易日期，再逐日使用 FinMind Sponsor `TaiwanStockMarginMaintenance` 的全市場模式，
把股票代碼、融資餘額、調整後融資成本線、融資成數與融資維持率寫入唯一的本機研究 DuckDB。
日期混入、代碼重複、非有限數值、負餘額、非正成本／成數／維持率、既有主鍵內容衝突或批次雜湊錯誤
一律拒絕。Provider 對已驗證交易日回傳空資料時，批次明列 `missing_provider_dates`，該日不補值且研究
固定空手。來源只涵蓋有融資餘額且當日有交易的上市／上櫃標的，並可能包含 ETF、ETN、TDR 等工具；
不得冒充全體普通股、TWSE-only或固定歷史成分。官方文件標示約22:30更新，因此研究只從下一交易日
使用。DuckDB batch 為本機Research-only、`qualification_eligible=false`，沒有Signal、Paper、Risk、
Broker、Automation或Live效果；`data status`回報批次數、唯一列數、日期數及範圍。

`securities-lending-all` 只接受 `TAIWAN-SECURITIES-LENDING-ALL`，每批最多 367 個日曆日。它逐日使用
FinMind `TaiwanStockSecuritiesLending` 的全市場模式，把每筆借券成交保存到本機研究 DuckDB；同股票
同日多筆成交是合法交易，不會錯誤去重。日期、股票、交易類型、正成交量與非負有限費率必須有效；
`original_return_date` 與 `original_lending_period` 只原樣保存、不進訊號，因歷史資料可能空白、為 0
或早於成交日。Provider 缺日明列並固定空手。研究聚合固定先算每檔成交量加權費率，再算四碼證券的
跨股票中位數；不得把借券成交直接稱為借券賣出或方向性空單。資料為Research-only、
`qualification_eligible=false`，沒有Signal、Paper、Risk、Broker、Automation或Live效果。

`tx-txo-dealer-volume` 配對 FinMind 的 TX 期貨與 TXO 選擇權券商每日成交量，每批最多367個日曆日，
以已驗證TX交易日請求並保存到本機研究 DuckDB。它驗證券商代碼、商品、日期、非負整數成交量與
日夜盤唯一性，保存原始日盤／夜盤列，並只對日盤正成交量計算券商家數、總量與 HHI；缺日固定空手。
資料沒有買賣方向，CLI 固定輸出
`directional_information=none`；不得由成交量猜多空，也不得授予 Signal、Paper、Risk、Broker 或 Live。

### Borrowing fee daily projection

`data project --dataset securities-lending-fee-crowding` reads verified, bounded
securities-lending batches from the existing historical store. It uses the same
volume-weighted per-stock fee and cross-sectional median SQL as the backtest,
then writes immutable daily JSONL facts with source batch hashes. It makes no
provider or account request. The decision reader only receives these facts,
not the raw transaction database. Observations are usable from the next trading
day; missing completed-date facts or insufficient prior observations cannot
produce an entry signal. This command does not grant Paper or Live authority.

For securities-lending raw data, `data status` distinguishes `requested_end`
(the greatest batch end) from `continuous_start` / `continuous_end` (the first
unbroken calendar range). Daily refresh resumes from continuous coverage and
keeps empty non-trading batches, so a later batch cannot hide an earlier gap.
The projection reader requires the frozen auxiliary start, not merely the last
observation date; publishing a shorter snapshot cannot shorten its threshold history.

`data compare-projections` is an Owner-approved, read-only diagnostic for two
existing fee projections. It accepts data SHA-256 values, never arbitrary file
paths, and resolves them only through the fixed product index. It rechecks the
manifest/data hashes, feature contract, equal requested dates and equal source
batch provenance; it does not reread the raw transaction database. If a content
hash was published more than once, the latest indexed manifest is verified and
returned as evidence. Each index/manifest/data read is capped at 8 MiB, and
symlinks are rejected.

The output counts every differing row and reports at most 20 examples with an
explicit truncation flag. It also invokes the same frozen fee-threshold function
and parameters as the Paper reader, without an epsilon or rounded comparison.
`fee_threshold_changed_count` covers that fee gate only: Regime, execution,
portfolio selection and trade outcomes are not recomputed. The command neither
publishes projections nor grants trading/Qualification authority, and makes no
provider, account, Broker or SQLite call.
