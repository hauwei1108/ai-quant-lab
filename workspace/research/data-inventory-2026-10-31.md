# 研究資料盤點與下載優先順序（2026-10-31）

來源：Owner 2026-10-31 08:54 台北「還要分一個任務 先評估之後策略可能會用到的數據 開始從finmind下載」。研究範圍是毫秒級以外的所有頻率（`research-scope-all-frequencies`）。本檔只記資料，不授予任何 Strategy、Paper、Risk、Broker 或 Live 權限；所有資料都在 Paper 主機 Development container 的 `workspace/data/market`，研究機透過 `research-export → sync-data` 取用。

## 1. Development 現況（2026-10-31 09:00～09:30 台北，以 `market data status` 逐一查證）

| 頻率用途 | 資料集（`--product`） | 來源 | 範圍 | 本次動作 |
| --- | --- | --- | --- | --- |
| 日線、多日、事件 | `TX` 期貨日線（含夜盤列） | FinMind `TaiwanFuturesDaily` | 2017-01-03～2026-10-30 | 補 10/29～10/30 |
| 日線、多日、事件 | `TMF` 期貨日線 | FinMind `TaiwanFuturesDaily` | 2024-07-29～2026-10-30 | 補 10/30 |
| 分鐘日內（日盤） | `TX --dataset futures-kbars-from-tick` | FinMind `TaiwanFuturesTick` 聚合 | 2021-01-04～2026-10-30 | 補 10/29～10/30 |
| 分鐘日內（日盤） | `TMF --dataset futures-kbars-from-tick` | 同上 | 2024-07-29～2026-10-30 | 補 10/29～10/30 |
| 分鐘日內（夜盤） | `TX --dataset futures-kbars-from-tick --session night` | 同上（15:01～05:00，840 根） | 2021-01-04～2026-10-29 夜 | **新下載**（2026-10-31～11-01，1,395 個完整夜、排除 16 夜） |
| 分鐘日內（夜盤） | `TMF --dataset futures-kbars-from-tick --session night` | 同上 | 2024-07-29～2026-10-29 夜 | **新下載**（547 個完整夜、排除 0 夜） |
| 日線（選擇權結構） | `TXO-OPTION-DAILY` | FinMind `TaiwanOptionDaily` | 2019-01-02～2026-10-30 | 補 10/29～10/30 |
| 日線（籌碼） | `TX-INSTITUTIONAL` 外資期貨＋選擇權部位 | FinMind 期貨／選擇權三大法人 | 2018-06-05～2026-10-30 | **新下載**（6,138 列） |
| 日線（籌碼） | `TX-DEALER-HEDGING` 自營商部位 | 同上 | 2018-06-05～2026-10-30 | **新下載**（6,138 列） |
| 日線（籌碼） | `TX-TXO-DEALER-VOLUME` 券商成交量（含盤後） | FinMind `TaiwanFutures/OptionDealerTradingVolumeDaily` | 2021-04-01～2026-10-30 | **新下載**（6 批，約 27.2 萬列） |
| 隔夜、夜盤 | `US-RISK` 美股收盤 | 官方美股收盤 | 2017-01-03～2026-10-28 | **新下載**（2,469 列） |
| 日線（籌碼） | `TX-LARGE-TRADER` 大額交易人 | TAIFEX 官網 | 2018-01-02～2026-10-30 | **新下載**（8 批、12,876 列）；一次請求 2018～2026 整段會回 `taifex_large_trader_unavailable`，改成一年一批就成功 |
| 日線（籌碼） | `TXO-PUT-CALL` 買賣權比 | TAIFEX 官網 | 2018-01-02～2026-10-30 | **新下載**（2 批、2,146 列） |
| 日線（現貨廣度） | `TAIWAN-FOUR-DIGIT-WEAK-CLOSE-BREADTH` | FinMind 全市場日價 | 2017-01-03～2026-10-28 | 不動 |
| 日線（現貨廣度） | `TAIWAN-MARKET-CAP-NARROW-LEADERSHIP` | FinMind | 2019-01-02～2026-10-28 | 不動 |
| 日線（現貨籌碼） | `TAIWAN-SECURITIES-LENDING-ALL` | FinMind | 2021-01-04～2026-10-28 | 不動 |
| 其餘 18 個現貨衍生資料集 | 四碼廣度、外資買超廣度、融資、當沖、借券壓力、槓反 ETF 等 | FinMind | Development 沒有 | 不下載：對應家族在 2026-08 週期都已淘汰；新假說要用時再補（多數一批幾分鐘） |

## 2. 各頻率缺口與優先順序

1. **已完成（現有工具，本次下載）**：上表「新下載」與「補」各列。日線、多日、事件型（結算日、月底、季底）需要的資料現在都齊，月底／季底只需日線與交易日曆，不需新資料。
2. **夜盤分鐘棒：已完成（2026-11-01）**。Owner 同意方案 `workspace/plans/2026-10-31-finmind-tick-night-minute-bars.md` 後加了 `--session night`（main 84f6dd9），近月一夜最多 60 分鐘沒成交以前收補值（Owner 2026-10-31 17:11）。範圍與排除夜見上表與 `workspace/decisions/2026-10-30-finmind-tick-minute-bars.md` 狀態段；回測用 `backtest run --minute-source finmind-tick` 讀，仍只算探索證據。
3. **第三優先：秒級／逐筆原始資料**。只供研究（Go Runtime 目前只能固定時間進場）。TX 一天逐筆數十 MB，全期保存需數十 GB，Paper 主機與研究機（60 GB）都不夠放全期；等有具體秒級假說時，只抓該假說需要的日期，存在研究機。
4. **不建議**：`TaiwanOptionVix`（只有 2026-03 起，歷史太短）、`TaiwanBusinessIndicator`（缺發布時間，會偷看未來）、月營收（同樣缺時間戳）。

## 3. 執行紀錄

- 全部經 SSM `ai-quant-lab-agent-paper-ops` 的 `run-tool` 在 Development 執行，週六非交易時段，一次一個指令；每批 2～30 秒。FinMind 方案確認為 sponsor、每小時 6,000 次。
- 大額交易人與買賣權比走 TAIFEX 官網（FinMind 同類資料沒有 CLI 分支，TAIFEX 已涵蓋 2018 起，不必另做）。
- `US-RISK` 只到 2026-10-28：官方來源尚未提供 10/29～10/30，下次同步會補。
- 研究機要用新資料：研究串下一次 `research-export` 會自動帶上（打包整個 `workspace/data/market`）。
- 10/30 之後的新資料沒有排程，要用時在盤外（台北 08:00～14:30 以外）再跑一次同步。
