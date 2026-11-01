# 方案：研究批次 6（期現價差反向；選擇權買賣權隱含波動差）

狀態：**待核准**（合併本 PR 即核准批次 6 的範圍、兩個候選與 Research Context；不授予任何 Strategy 升級、Paper、Risk、Broker 或 Live 權限）。

來源：批次 5 收尾後 Owner 2026-11-01 14:09 要求「網路上爬爬看有沒有什麼資訊，或是我們的歷史研究」。盤點（`/mnt/project-files/research/2026-11-01-next-batch-idea-scan.md`）結論：118 個研究週期裡不綁 Regime、可凍結的老點子已用完；網路與文獻 7 個點子中 5 個已被既有研究否定，只剩兩個新訊號來源。Owner 14:29 在決策卡選「期現價差 + IV 差兩個都跑」。

## 1. 目標與完成條件

一句話目標：在不改 Paper／Live 的前提下，對兩個事前凍結、不綁 Regime 的新訊號（B1 期貨相對現貨的價差偏離、B2 選擇權相對期貨的買賣權隱含波動差）各跑一次 TX 發現與（存活時）TMF 轉移，用 Owner 2026-10-30 的散戶門檻（`backtest retail-gates`）分級。

可觀察的完成條件：

1. Development 有加權指數（TAIEX 價格指數，非報酬指數）日線，涵蓋 2020-10-01～2026-10-28，經 `market data status` 檢查無缺日。
2. `tx-daily-event-multiday` 新增 family `basis_deviation`（§4.1）與 `option_iv_spread`（§4.2），各有 Golden Tests；B1、B2 假說與 Config 在看任何結果前另一個 commit 凍結。
3. B1、B2 各有 TX 發現 Run（6 點、8 點各一次）；通過散戶門檻才各跑 TMF 轉移一次。
4. 結論寫進 `workspace/research/cycles/research-20261101-batch-6/`，含 `owner_evaluation_standard_20261030` 分級；正式候選 ≤2。
5. 每完成一個候選就在工作串回報一次。不碰 Paper 交易容器；研究機只跑 run-tool，結束後清批次與 S3 暫存。

## 2. 已知事實（2026-11-01 以 Repo、資料盤點與文獻查證）

| 事實 | 來源 |
| --- | --- |
| 118 個研究週期沒有任何假說用「期貨與現貨的價差」當訊號；只在幾個 batch.yaml 的資料描述出現 basis 字樣 | `workspace/research/cycles/` 全文搜尋 |
| 元大期貨作者（2024-03）MultiCharts 回測：價差（台指期收盤 − 加權指數收盤）低於其 3 根均值做多、高於做空，3% 停損停利、結算週三平倉，2017–2023 一口淨利約 351 萬、最大虧損約 41 萬；作者說多單貢獻大部分、空單差，並警告除權息季逆價差會放大；沒有交易次數、成本與滑價 | aplus.trading「台指期正逆價差策略」 |
| 鉅亨網 2026-07-03：台指期正價差主要來自除權息蒸發點數，以「原始價差」看會低估真實價差；沒有主張價差能預測報酬 | news.cnyes.com/news/id/6522027 |
| Chen（EFMA 2017）：TXO 同履約價、同到期的買權減賣權隱含波動（成交量加權）為正時，加權指數之後 5 分鐘到約 175 分鐘報酬偏正；2007–2015 以台指期近月做 5 分鐘交易，成本後每年為正。該文用現貨當標的，所以訊號混入股利與期現價差 | EFMA 2017 conference paper（未見期刊發表） |
| 我們已測過的選擇權訊號：P/C 比（0813、批次 4 皆否定）、下檔偏斜（coverage 不足）、ATM 隱含漲跌幅（否定）、隱含／實現波動分辨 Regime（否定）。都不是買權減賣權的隱含波動差 | 對應 `research-2026081x/082x/0831` 結論 |
| Development 有 `TXO-OPTION-DAILY`（FinMind `TaiwanOptionDaily`，2019-01-02～2026-10-30），每列含 `contract_date`、`strike_price`、`call_put`、`trading_session`、`settlement_price`、`open_interest`，原始列另含 `close`、`volume` | `tools/backtest/bin/backtest.py` `load_txo_option_daily`；資料盤點 |
| Development **沒有**加權指數價格指數日線；`market` 只有 `TAIWAN-TAIEX-TPEX-TOTAL-RETURN-RELATIVE`（報酬指數，含股利再投資，不能拿來算期現價差） | `tools/market/bin/market.py`；`tools/market/CLI.md` |
| TX 日盤收盤 13:45，加權指數收盤 13:30（集合競價）；直接相減會把最後 15 分鐘的期貨波動當成價差。FinMind 逐筆聚合的 TX 日盤分鐘棒自 2021-01-04 起、TMF 自 2024-07-29 起已在 Development | `research-data-inventory` 記錄；main 3247b2f |
| TXO 日盤收盤與 TX 日盤收盤都是 13:45，兩者同時點 | 期交所交易時間 |
| `tx-daily-event-multiday` 同時只持一個部位，持倉期間的新事件不計入；380 點停損以日線 high／low 判定、跳空以 open 成交；視窗內換約或距到期不足即不進場 | `tools/backtest/lib/daily_event_multiday.py`；`tools/backtest/CLI.md` |
| 散戶門檻：交易 ≥12 筆過關（8～11 證據偏少，<8 線索）；擋人關卡＝總損益 >0、成本加倍 >0、拿掉最大一筆 >0；PF／MDD／bootstrap／Sharpe 只揭露 | `backtest retail-gates`（main baca402） |
| TX 自 2025-05-29 無 Bear Regime；Owner 2026-10-31「不要依賴 bear regime」 | 批次 4、5 方案 |

## 3. 候選（看結果前固定）

| # | 候選 | 規則 | 需要 | 判定依據 |
| --- | --- | --- | --- | --- |
| B1 | **期現價差反向做多**（basis deviation long） | 交易日 D 的價差 = TX 近月 **13:30 分鐘棒收盤** − 加權指數 D 日收盤（點）。偏離 = 價差 − 前 5 個交易日價差的平均；這 6 天必須是同一個近月合約，否則當日無訊號（換約不比較）。偏離在前 60 個有效偏離中的分位 ≤0.10（嚴格小於比例，與 P1、V1 同一語義）→ D+1 日盤 open 做多近月 R1，持有 3 個交易日到第 3 日日盤 close；380 點保護停損；距到期 <3 日或持有窗內換約不進場；只做多 | 加權指數日線（§4.3）；TX 日盤分鐘棒（2021 起） | TX 發現 2021-01-04～2024-12-31（2021 前 65 個交易日為暖機）；TMF 轉移 2024-07-30～2026-10-28，訊號仍用 TX 價差 |
| B2 | **買賣權隱含波動差**（call−put IV spread） | 交易日 D 取 TXO 近月**月選**（不含週選；距到期 3～60 個日曆日），同履約價買權與賣權日盤 `close` 都有成交（`volume` ≥1）且履約價在 F 的 ±5% 內；以 Black-76（標的 F = 同到期月 TX 日盤收盤，r = 1.5% 年利率，到期時間以日曆日／365）反解兩邊隱含波動；VS = Σ w·(IV_call − IV_put)，w = min(call 量, put 量) / Σ min。VS 相對前 60 個交易日 VS 的平均與標準差：z ≥ +2 → D+1 日盤 open 做多，z ≤ −2 → 做空；當日 close 歸零；380 點保護停損；有效配對 <3 組或歷史不足 60 日當日無訊號 | 現有 TXO-OPTION-DAILY；IV 反解（§4.2） | TX 發現 2019-04-01～2024-12-31（2019-01～03 暖機）；TMF 轉移同 B1，訊號用 TXO／TX |
| — | 週三週選結算效應 | Idea 記錄 | 弱先驗，教學文沒有數字 | 不佔正式名額 |
| — | 農曆年前效應 | Idea 記錄 | 事件約 8 年 8 個，與 H1（已否定）、E1 視窗重疊 | 不佔正式名額 |
| — | 五個綁 Bear／Sideway 未跑回測的舊週期 | Idea 記錄 | 2025-05-29 後無 Bear，Owner 不要依賴 Bear | 不重啟 |

事前聲明：

- B1 事前預期：**中低**。機制：期貨相對現貨突然變便宜（逆價差擴大或正價差收斂過快）多半是期貨端短暫的賣壓或避險，之後期貨會向現貨靠攏。只做多，因為原作者回測與「台股長期偏多、正價差常態」都指向空單差。用 13:30 分鐘棒而不是 13:45 收盤，避免把最後 15 分鐘的期貨走勢誤當價差；只比同一合約的 6 天，避免換約與除權息季的價差跳動。
- B2 事前預期：**低**。用期貨當 Black-76 標的後，同履約價的買賣權隱含波動差，本質上是「選擇權組出來的合成期貨」比實際期貨貴或便宜（put-call parity 的偏離除以 vega），已去掉股利與期現價差，比原文更乾淨，但原文的效應在 5 分鐘級，日線版本可能已被套利掉。兩個方向都做，因為機制本身對稱。
- 看結果後不改分位（0.10）、z 門檻（2）、回看長度（5／60）、持有天數（B1 3 日、B2 1 日）、停損、價格帶（±5%）、利率或方向；不試 13:45 收盤版本、不試 B1 做空。
- 兩個候選都不使用 Regime；不重新定義 Regime。
- 兩個都只算探索證據：B1 的 TX 分鐘棒是 FinMind 逐筆聚合（exploratory ceiling）；B2 的選擇權 close 可能是當日較早的成交價（日線沒有最後成交時間），以成交量 ≥1 與 ±5% 價格帶降低但無法消除。

## 4. 設計（最小必要）

### 4.1 B1：`tx-daily-event-multiday` family `basis_deviation`

- `parameters` 剛好含：`event_family: basis_deviation`、`direction: long`、`basis_price_time: "13:30"`、`baseline_sessions: 5`、`lookback_signals: 60`、`deviation_percentile: 0.10`、`holding_trading_days: 3`、`protective_stop_points: 380`、`minimum_trading_days_to_expiry: 3`。
- 輸入：日線 `day_series`（執行）、TX 日盤分鐘棒中 13:30 那根的 close 與合約（`--minute-source finmind-tick`）、加權指數日線 close。三者以日期精確配對；缺任一即當日無訊號並記 `basis_input_missing`。
- 分位只用更早的 60 個有效偏離，不含當日。訊號在 D 日 13:30 後可得，D+1 open 進場，沒有前視。
- Engine 版本 1.3.0；`CLI.md` 補契約。
- Golden Tests：偏離在最低 10% → 次日 open 做多、第 3 日 close 出場；偏離不在最低 10% → 現金；6 天內換約 → `basis_contract_mismatch`；歷史不足 60 個有效偏離 → `lookback_history_insufficient`；缺 13:30 分鐘棒或缺加權指數 → `basis_input_missing`；分位嚴格小於語義與並列；持有中 low 觸及停損 → 停損價出場、跳空 → open；持有窗內換約不進場；持倉中的新訊號不計。

### 4.2 B2：`tx-daily-event-multiday` family `option_iv_spread`

- `parameters` 剛好含：`event_family: option_iv_spread`、`directions: [long, short]`、`option_contract: nearest_monthly`、`minimum_option_calendar_days: 3`、`maximum_option_calendar_days: 60`、`moneyness_band: 0.05`、`minimum_leg_volume: 1`、`minimum_pairs: 3`、`risk_free_rate: 0.015`、`lookback_sessions: 60`、`z_threshold: 2.0`、`holding_trading_days: 1`、`protective_stop_points: 380`、`minimum_trading_days_to_expiry: 3`。
- Black-76 隱含波動用二分法在 [0.01, 3.0] 反解（容差 1e-6、最多 200 次）；價格低於內含價值或無解的那一腿整組丟棄並計數 `iv_unsolvable_legs`。
- 標的 F 是與月選同到期月份的 TX 日盤 close；該月份 TX 不存在（例如月選到期月不是近月）即當日無訊號。
- 平均與標準差只用更早的 60 個有效 VS，不含當日；標準差為 0 時無訊號。
- Golden Tests：以已知參數算出的 Black-76 價格反解回原波動（買權、賣權、價內、價外）；parity 成立時 VS = 0；買權加價 → VS > 0；z ≥ 2 做多、z ≤ −2 做空、其餘現金；有效配對不足 → `option_pairs_insufficient`；週選列不納入；±5% 帶外不納入；單腿量 0 不納入；歷史不足 → `lookback_history_insufficient`；同日停損優先；距到期不足不進場。

### 4.3 資料：加權指數日線

- `market data sync --source finmind --dataset taiex-price-index --product TAIEX-PRICE-INDEX --start 2020-10-01 --end 2026-10-30`（新 dataset；FinMind `TaiwanStockPrice` 的 `TAIEX` 列，只收 date、open、max、min、close）。合約：`decision_usable_from: same_day_after_close`、`research_only: true`、`qualification_eligible: false`。`data status` 檢查與 TX 日盤交易日逐日相符。
- 由我在 Paper 主機 Development 以 `run-tool` 下載（一批，約幾分鐘）；FinMind 金鑰在主機上，不讀不輸出。下載前確認沒有其他串正在用 Paper 主機。
- 這是 `tools/market` 的新 dataset，與 Paper 交易程式無關，依 git-flow 直接進 main。

### 4.4 寫回與分流

同批次 2～5：Engine 與 dataset 進 main → 假說與 Config 另一個 commit 凍結 → research-export（含新的加權指數）→ 研究機 run-tool → research-import 進 Development 試驗紀錄 → 結論與散戶門檻分級寫研究週期目錄；存活者由 Owner 決定是否進暫定准入備選。FinMind 衍生棒、日線停損代理與選擇權日線收盤都不能作准入證據（E1 先例：進 Paper 前在 Development 用正式資料重跑一次）。

## 5. 不納入

- 任何 Strategy 升級、准入、Paper 切換、Release；Regime 定義修改；參數搜尋。
- B1 做空、B1 用 13:45 收盤的版本、B2 用現貨當標的的版本、B2 的 5 分鐘版本（需要選擇權逐筆，Development 沒有）。
- 週三結算、農曆年前、Regime 綁定舊週期。

## 6. 需要 Owner 決定

- **D1 本 PR 合併＝核准 B1、B2 兩個候選、兩個 Engine family、加權指數 dataset 與本批 Research Context**（`workspace/context/research-batch-6-20261101.yaml`）。
- **D2 評估結束日**固定 2026-10-28（同批次 1～5）。

## 7. 驗證

- 兩個 family 與新 dataset 的 Golden Tests 全綠；`python -B -m unittest tools.backtest.tests.test_daily_event_multiday`、`python -B -m unittest tools.backtest.tests.test_backtest_cli`、`python -B -m unittest discover -s tests/harness`、`go test ./tests/repositoryhygiene/...`；market 的對應測試。
- 假說與 Config 在 Engine 合併後、看結果前另一個 commit 凍結。
- 不碰 Risk、Broker、Execution、Paper 控制程式，不跑 `safety-reviewer`。

## 8. 估工

- 加權指數 dataset 與下載：約 2 小時。
- B1 family 與測試：約半個工作天（要接分鐘棒的 13:30 收盤）。
- B2 family 與測試：約半到一個工作天（IV 反解與配對）。
- Run、結論與回報：約 2 小時。研究機開機約 3 小時。
- 核准後約 1～1.5 個工作天出兩個候選的 TX 結果。

## 9. Rollback

研究只產生證據。兩個新 family 與新 dataset 預設不啟用、只由凍結假說指名；要撤回就刪 family、dataset 與假說檔。刪研究機批次與 S3 暫存即可；不動 Paper。
