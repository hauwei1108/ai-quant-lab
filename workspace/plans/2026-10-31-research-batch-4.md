# 方案：研究批次 4（跨頻率盤點；多日事件與選擇權情緒）

狀態：**待核准**（合併本 PR 即核准批次 4 的範圍與兩個候選；不授予任何 Strategy 升級、Paper、Risk、Broker 或 Live 權限）。

來源：2026-10-31 Owner 08:24「除了毫秒級的策略 其他各種頻率我都想做看看」、08:01「不要依賴 bear regime」，以及 08:54 另開的資料下載串已於 09:40 把三大法人、自營商、大額交易人、買賣權比、券商成交量、美股收盤補到 2026-10-30（`workspace/research/data-inventory-2026-10-31.md`）。批次 3 結論（`research-20261031-batch-3/conclusion-n1.yaml`、`conclusion-n2.yaml`）：開盤區間突破與結算日尾盤延續在 TX 上都沒有 Edge；日內「開盤後固定時間進場」家族已連續三批失敗，本批次把重心移到多日與事件型。

## 1. 目標與完成條件

一句話目標：在不改 Paper／Live 的前提下，先把「頻率 × 資料可得 × Runtime 可執行 × 是否已測」盤點成一張表（§2），再對兩個事前凍結、不綁 Regime 的**多日**假說各跑一次 TX 發現與（存活時）TMF 轉移，以 Owner 2026-10-30 的散戶門檻（`backtest retail-gates`）分級。

可觀察的完成條件：

1. §2 的跨頻率表進 Repo，之後每批候選都先對照這張表，不再只提日內想法。
2. 新 Engine `tx-daily-event-multiday`（§4）有 Golden Tests；兩個假說與 Config 在看任何結果前 commit。
3. E1、P1 各有 TX 發現 Run（6 點、8 點各一次）的 run_id、假說與 Config SHA；兩個方向分開套散戶門檻（E1 只做多）；存活方向才跑 TMF 轉移一次。
4. 結論寫進 `workspace/research/cycles/research-20261031-batch-4/`，含 `owner_evaluation_standard_20261030` 分級；正式候選 ≤2。
5. 每完成一個候選就在工作串回報一次。不碰 Paper 交易容器；研究機只跑 run-tool，結束後清批次與 S3 暫存。

## 2. 跨頻率盤點（2026-10-31，以 Repo 與資料盤點查證）

「已測」指 `workspace/research/cycles/` 有凍結假說與結論；「Runtime」指 Go Paper Runtime 目前能執行的持倉型態：日盤固定時間進出（同日歸零）與多日持倉（`tx-trend-following` 系列已在 Paper 跑）。

| 頻率 | 想法家族 | 資料（Development） | Runtime | 已測狀況 | 本批次 |
| --- | --- | --- | --- | --- | --- |
| 日內（分鐘） | 開盤區間／10 分 K 突破、開盤 VWAP、開盤衝擊 | TX／TMF FinMind-tick 日盤分鐘棒 2021～ | 可（固定時間進出） | 0813 開盤衝擊、0825 VWAP 系列、C2、N1 皆否定 | 不再提；需新機制才重開 |
| 日內（分鐘） | 結算日尾盤延續 | 同上 | 可 | N2 否定（48 個結算日 PF 0.38） | 關閉 |
| 日內（分鐘） | 前一日分鐘結構（尾盤量價、開盤失敗） | 同上 | 可 | 0811 minute-structure 零合格 | 關閉 |
| 日內（分鐘） | 夜盤爆量做空 | **缺夜盤分鐘棒**（資料串正在問 Owner 要不要做 `--session night`） | 可（日盤開盤進場） | 未測 | Idea 記錄，等資料 |
| 日內（分鐘） | 逐筆／秒級（Tick time burst 等） | 0826 用過局部逐筆；全期逐筆數十 GB 放不下 | **不可**（Runtime 無逐筆進場） | 0826 Sideway 版本 completed | 不納入：Runtime 執行不了 |
| 日線（籌碼） | 外資期貨／選擇權部位、自營商避險、全市場 OI | TX-INSTITUTIONAL、TX-DEALER-HEDGING 2018-06～、TX 日線 OI | 可（次日日盤或多日） | 0812／0813／0822 全部否定；唯一通關的「外資期貨＋TXO 一致」Paper 證據未持續 | 不重跑 |
| 日線（籌碼） | 大額交易人 COT 正規化（52 週 0～100） | TX-LARGE-TRADER 2018-01～（**新**） | 可 | 0813 六個假說用 252 日分位（level／change）零合格，淨損 −4,600 點量級；COT 正規化＝同一分位機制換寫法 | Idea 記錄為 covered_by_20260813；不跑 |
| 日線（選擇權情緒） | P/C 未平倉比極端逆向 | TXO-PUT-CALL 2018-01～（**新**，官方檔只有日期無公布時間，`qualification_eligible=false`） | 可（多日） | 0813 只測**次日日盤**（≥80 趟、12 點成本門檻）否定；多日持有未測 | **P1 正式候選**（多日持有版本；明示為同家族不同曝險，exploratory_only） |
| 日線（選擇權結構） | ATM 隱含波動、下檔 Skew、OI 重心 | TXO-OPTION-DAILY 2019～ | 可 | 0825／0831 全綁 Bear／Sideway，多為 coverage_insufficient；0831 IV/RV 診斷否定 | 不納入：拿掉 Regime 的版本仍是同機制，且 Owner 不要重定義 Regime |
| 日線（現貨廣度） | 四碼廣度、融資、借券、當沖、類股 | 多數 Development 沒有 | 可 | 0821～0829 大批 coverage_insufficient 或否定 | 不納入 |
| 日線（跨市場） | 美股收盤→台指日盤／夜盤 | US-RISK 2017～（**新**） | 可 | 0812 global-risk-night、0813 nasdaq-leadership、0829 linkage-drift 皆否定或無結論 | 不重跑 |
| 多日（趨勢） | 雙均線（20／120）兩方向、Donchian 高波動突破 | TX 日線 2017～（Development）；0815 用長資料 | 可（已在 Paper） | 0815 baseline 兩方向：獲利全來自做多，做空虧損 → 否定；Bull 版 B2 在 Paper | 不重跑無 Regime 版（已等於 0815 baseline） |
| 多日（均值回歸、Carry） | Sideway 均值回歸、Calendar Spread、Directional Carry | TX 日線＋次月 | 可 | 0815 Carry 保留為 unqualified survivor、Spread 否定 | 不納入本批 |
| 多日（事件） | **月初效應**（Turn-of-month）：月末最後一日開盤做多，持有到次月第 3 個交易日收盤 | TX 日線 2017-01-03～（96 個月）；TMF 2024-07-29～（27 個月）；只需交易日曆 | 可（多日持倉） | **從未測**（0813 post-expiry 只看結算隔日） | **E1 正式候選** |
| 多日（事件） | 季末／MSCI 調整日、長假前 | TX 日線 | 可 | 未測 | 事件數太少（季末 32、長假 8）；Idea 記錄 |
| 週 | 星期效應（週一／週五無條件） | TX 日線 | 可 | 0825 只測 Bear 週五 → coverage_insufficient | Idea 記錄；弱先驗，不佔正式名額 |
| 多日（籌碼） | 券商成交量（含盤後）集中度 | TX-TXO-DEALER-VOLUME 2021-04～（**新**，27 萬列） | 可 | 0826 dealer-volume-concentration coverage_insufficient（Regime 綁定） | 需先讀欄位再定義機制；留批次 5 |

Idea 共 10 個（上表「本批次」欄非「不納入／不重跑」者＋兩個正式候選），正式候選 E1、P1 兩個，皆不綁 Regime。

## 3. 候選（看結果前固定）

| # | 候選 | 規則 | 需要 | 判定依據 |
| --- | --- | --- | --- | --- |
| E1 | **月初效應做多** | 每個日曆月的最後一個交易日（依已驗證交易日曆）日盤開盤做多 TX 近月 R1；持有到次月第 3 個交易日日盤收盤歸零；保護停損 380 點（以日線 low 觸及為準，跳空穿越以當日 open 成交）；月末到次月初不跨第三個週三，不換約；只做多，不做反向 | 新 Engine family `turn_of_month`；Golden Tests | TX 發現 2017-01-03～2024-12-31（96 個事件）一次；過散戶門檻才跑 TMF 2024-07-30～2026-10-28（27 個）一次 |
| P1 | **P/C 未平倉比極端逆向（多日）** | 以期交所官方 TXO 未平倉 P/C 比；比值在過去 252 個完整報告日的分位 ≥0.90 → 次一交易日日盤開盤做多；≤0.10 → 做空；持有 5 個交易日後日盤收盤歸零；保護停損 380 點；持倉期間不加碼、不重新進場；距到期 <3 個交易日不進場 | 同一 Engine family `put_call_oi_ratio_extreme` | TX 發現 2019-01-02～2024-12-31（2018 年暖機）一次；兩方向分開套散戶門檻；存活方向才跑 TMF 2024-07-30～2026-10-28 一次 |

事前聲明：

- E1 事前預期：中低。月初效應在全球股市文獻常見（資金流入與再平衡），台指期未見公開回測；96 個事件遠超散戶門檻 12 筆。它是本批次唯一與既有研究完全不重疊、資料齊、Runtime 可執行的多日想法。
- P1 事前預期：低。0813 的次日日盤版本否定；多日持有是不同曝險（情緒極端需要幾天回歸），不是調參，但同一家族已看過 TX 日線，`evaluation_use` 固定 `exploratory_only`；P/C 官方檔無公布時間，結果永不作准入證據。
- 看結果後不改分位（0.90／0.10）、持有天數（5）、月初視窗（最後 1 日→第 3 日）、停損或方向；不試 0.85、不試 3 天或 7 天、不試「最後 2 日」。
- 兩個候選都不使用 Regime；不重新定義 Regime。

## 4. 設計（最小必要）

新 Engine `tx-daily-event-multiday`（研究專用，Research Hypothesis Run 契約）：

- 輸入：TX／TMF 日線（日盤列）、已驗證交易日曆、產品規格；P1 另讀 `TXO-PUT-CALL` Snapshot。
- `event_family`: `turn_of_month`（長方向固定 long；`entry_day: last_trading_day_of_month`、`exit_day_offset_next_month: 3`）或 `put_call_oi_ratio_extreme`（`lookback_observations: 252`、`upper_percentile: 0.90`、`lower_percentile: 0.10`、`holding_trading_days: 5`、`minimum_trading_days_to_expiry: 3`）。
- 共用：`entry: next_session_open`（訊號日之後第一個日盤 open）、`protective_stop_points: 380`（日線 low／high 觸及，跳空以 open 成交，同日停損優先於到期出場）、到期日前換約規則沿用 `tx-trend-following` 的 `minimum_trading_days_to_expiry`、同時最多一口、`end_of_window_flat: true`。
- 證據欄位：事件數、現金觀察日、每筆 entry／exit 日期與原因（`fixed_window_close`／`stop_loss`／`expiry_safety`）、信息截止日（P/C 用報告日後下一交易日）。
- Engine 版本從 1.0.0 起；`tools/backtest/CLI.md` 補契約；`tools/REGISTRY.yaml` 不需改（同一 `backtest run` 入口）。

### 4.1 Golden Tests

E1：非月末日零曝險；最後交易日 open 進場、次月第 3 交易日 close 出場；中間某日 low 觸及停損→當日停損價出場，跳空低開→open 出場；月末遇假日順延到正確的最後交易日；樣本窗內事件數等於月份數。P1：分位用過去 252 個完整報告日且不含當日；比值在分位之間現金；上極端做多、下極端做空；第 5 個交易日 close 歸零；持倉期間新極端不加碼；距到期 <3 日不進場；缺報告日→該日無訊號且記錄 gap。

### 4.2 寫回與分流

同批次 2、3：研究機 run-tool（新資料需一次新的 research-export）、Run 進 Development 試驗紀錄（research-import）、結論與散戶門檻分級寫研究週期目錄；存活者由 Owner 決定是否進暫定准入備選（S1 先例）。

## 5. 不納入

- 任何 Strategy 升級、准入、Paper 切換、Release；Regime 定義修改；參數搜尋。
- 夜盤分鐘棒、逐筆資料、券商成交量機制（批次 5 視資料串結果再提）。
- 本批次只跑 TX 日線與 TXO-PUT-CALL；不碰分鐘棒。

## 6. 需要 Owner 決定

- **D1 本 PR 合併＝核准 E1 與 P1 兩個候選與新 Engine**。只想先跑 E1（與既有研究零重疊、事件最多）請在串裡說「只跑 E1」，我會把 P1 改成 Idea 記錄。
- **D2 評估結束日**固定 2026-10-28（同批次 1～3）。

## 7. 驗證

- Engine Golden Tests（§4.1）全綠；`python -B -m unittest tools.backtest.tests.test_backtest_cli`、`python -B -m unittest discover -s tests/harness`、`go test ./tests/repositoryhygiene/...`。
- 假說與 Config 在 Engine 合併後、看結果前另一個 commit 凍結（同 N2 做法）。
