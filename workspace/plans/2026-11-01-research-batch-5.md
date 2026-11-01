# 方案：研究批次 5（日曆事件延伸；夜盤量能）

狀態：**待核准**（合併本 PR 即核准批次 5 的範圍與兩個候選；不授予任何 Strategy 升級、Paper、Risk、Broker 或 Live 權限）。

來源：批次 4 結論（`workspace/research/cycles/research-20261031-batch-4/conclusion-e1.yaml`）：唯一不綁 Regime、與既有研究零重疊的多日日曆事件 E1 過了散戶門檻並於 2026-10-31 進入暫定 Paper；同批 P1（P/C 極端逆向多日）否定。批次 4 §2 跨頻率表留給批次 5 的只剩三項：夜盤爆量做空（當時缺夜盤分鐘棒）、券商成交量集中度、以及被「事件數太少（約 8）」擱置的長假前效應。本批次重新清點後，長假前效應的事件數被低估（§2），夜盤分鐘棒已全部建成；券商成交量集中度仍沒有可凍結的方向，只記 Idea。

## 1. 目標與完成條件

一句話目標：在不改 Paper／Live 的前提下，對兩個事前凍結、不綁 Regime 的假說各跑一次發現與（存活時）轉移，以 Owner 2026-10-30 的散戶門檻（`backtest retail-gates`）分級：H1 用既有多日事件 Engine 加一個日曆 family；V1 用前一完整夜盤的量能做次日日盤做空。

可觀察的完成條件：

1. `tx-daily-event-multiday` 新增 family `pre_holiday`（§4.1）有 Golden Tests；H1 假說與 Config 在看任何結果前 commit。
2. `tx-prior-day-session-feature-intraday` 新增前一完整**夜盤**作為特徵來源與 `volume_burst` family（§4.2）有 Golden Tests；V1 假說與 Config 在看任何結果前 commit。
3. H1、V1 各有 TX 發現 Run（6 點、8 點各一次）；通過散戶門檻才跑 TMF 轉移一次。
4. 結論寫進 `workspace/research/cycles/research-20261031-batch-5/`，含 `owner_evaluation_standard_20261030` 分級；正式候選 ≤2。
5. 每完成一個候選就在工作串回報一次。不碰 Paper 交易容器；研究機只跑 run-tool，結束後清批次與 S3 暫存。

## 2. 已知事實（2026-11-01 以 Repo 與資料盤點查證）

| 事實 | 來源 |
| --- | --- |
| 批次 4 把長假前效應記為「事件數太少（約 8）」，只數了春節等連假。期交所每年**平日休市**約 10 個區塊：2026 年 18 個排定休市日合成 9 個前夕（元旦、春節、228、清明、五一、端午、中秋、國慶、聖誕），另有颱風臨時休市 2 日。2017～2024 依此估約 70～80 個「休市前最後交易日」 | `rules/calendars/taifex-2026.json`；`research-20261031-batch-4/batch.yaml` I7 |
| 長假前效應（pre-holiday effect）是全球股市文獻中最穩定的日曆異常之一，台股加權指數亦有研究；本 Repo 從未測過（0825 的 Bear 週五去風險化是不同機制且綁 Regime） | `workspace/research/cycles/` 全文搜尋 `holiday|長假`；`research-20260825-tx-bear-friday-de-risking` |
| `tx-daily-event-multiday` 1.1.0 以資料本身的日盤交易日為日曆（`turn_of_month` 用「下一個交易日落在不同月份」判月末），380 點停損以日線 low／high 判定、跳空以 open 成交；視窗內換約（`contract_roll_inside_window`）或距到期不足即不進場 | `tools/backtest/CLI.md` 788～793 行 |
| FinMind 逐筆聚合的夜盤分鐘棒已在 Development 備齊（2026-11-01 11:11，main 3247b2f）：TX 2021-01-04～2026-10-29 共 1,395 夜（排除 16 夜，美國假日與聖誕前後）；TMF 2024-07-29～2026-10-29 共 547 夜（排除 0）。完整夜盤 840 根 15:01–05:00，≤60 分鐘無成交補前收、量記 0、列標 `filled_from_previous_close`；回測以 `--minute-source finmind-tick` 讀取，只算探索證據；`data status --session night` 的 `excluded_signal_dates` 含已補回的舊排除夜，以 `complete_day_count` 為準 | `workspace/plans/2026-10-31-finmind-tick-night-minute-bars.md`；`tools/market/CLI.md` 344～352 行；資料準備串 2026-11-01 |
| 既有夜盤研究都用日線層級（0812 global-risk-night、0813 overnight-gap、0815 night-price-shock），沒有任何假說用夜盤**成交量**；`tx-prior-day-session-feature-intraday` 的 `volume_confirmed_return` 只讀前一完整**日盤** | `tools/backtest/lib/day_flat_features.py`；`tools/backtest/CLI.md` 442 行 |
| 券商成交量（TX-TXO-DEALER-VOLUME 2021-04～）只有家數、總量與 HHI；0826 的集中度假說綁 Regime 且 coverage_insufficient。沒有公開文獻給出「集中度升高→哪個方向」的先驗，拿掉 Regime 也寫不出可否證的方向 | `tools/market/CLI.md` 602～604 行；`research-20260826-finmind-dealer-volume-concentration` |
| Paper Runtime：多日 lane 同時只能有一個部位（E1 月末～次月第 3 交易日佔用）；多日 lane 持倉期間，日盤 lane 同契約做空會被 Risk 擋 | `internal/multidaypaper/book.go` 420 行；`internal/paperrisk` TMF portfolio 規則 |
| Owner 散戶門檻：交易 ≥12 筆過關（8～11 證據偏少，<8 線索）；擋人關卡＝總損益 >0、成本加倍 >0、拿掉最大一筆 >0；PF／MDD／bootstrap／Sharpe 只揭露 | `backtest retail-gates`（main baca402） |
| 研究漏斗：≤15 Idea、≤2 正式候選；同一凍結假說＋資料版本只跑一次；不搜參數 | `.claude/skills/strategy-research/references/funnel.md` |

## 3. 候選（看結果前固定）

| # | 候選 | 規則 | 需要 | 判定依據 |
| --- | --- | --- | --- | --- |
| H1 | **休市前做多**（pre-holiday long） | 若某交易日的下一個交易日之間隔著至少 1 個**平日**（週一至週五）休市日，該日就是「休市前最後交易日」（週末不算；連假只算一次；以資料本身的日盤交易日判定，臨時休市自然成立）。當日日盤 open 做多近月 R1，持有到休市後**第 1 個交易日**日盤 close 歸零（持有 2 個 session，跨一次連假）；保護停損 380 點（日線 low 觸及、跳空以 open 成交）；視窗內換約或出場日距到期 <3 日不進場；只做多 | `tx-daily-event-multiday` 加 family `pre_holiday`；Golden Tests | TX 發現 2017-01-03～2024-12-31 一次（估 70～80 個事件）；過散戶門檻才跑 TMF 2024-07-30～2026-10-28 一次（估 20～24 個） |
| V1 | **夜盤爆量做空**（night volume burst short） | 以前一完整夜盤（15:01–05:00，840 根）為特徵：夜盤總成交量 ≥ 過去 60 個完整夜盤成交量的第 90 百分位，**且**夜盤 close 低於夜盤 open（量大價跌）→ 次一日盤 08:46 open 做空近月 R1，380 點保護停損，13:43 歸零；夜盤不完整或歷史不足 60 夜即現金；只做空。量大價漲不做多（先驗不對稱：爆量下跌多為美股開盤後的風險事件外溢） | `tx-prior-day-session-feature-intraday` 加 `feature_session: night` 與 family `volume_burst`；Golden Tests | TX 發現 2021-01-04～2024-12-31 一次（約 960 夜，分位 0.90 估 95 個爆量夜、其中約半數價跌）；過散戶門檻才跑 TMF 轉移 2024-07-30～2026-10-28 一次 |
| — | 券商成交量集中度 | Idea 記錄 | 無可凍結方向 | 不佔正式名額 |
| — | 季末／MSCI 調整日 | Idea 記錄 | 事件 32 個，且與 H1、E1 視窗重疊 | 不佔正式名額 |
| — | 星期效應 | Idea 記錄 | 弱先驗 | 不佔正式名額 |
| — | 結算週前段做多 | Idea 記錄 | 多日 Engine 的 `contract_roll_inside_window` 規則會把結算週視窗全部跳過，要先改 Engine 用次月契約；先驗低 | 批次 6 再議 |
| — | E1 的 TX 版本 | 不是研究 | TX 發現已過門檻，但 TX 每點 200 元超出「每個策略一口」的散戶尺度 | 不納入 |

事前聲明：

- H1 事前預期：**中**。機制是連假前空頭回補與流動性溢酬；文獻穩定，本 Repo 未測，事件數遠超 12。弱點：與 E1 同屬「日曆做多」，多頭年集中的問題會一樣，結論必須揭露逐年損益；春節前夕若落在月末會與 E1 視窗重疊（Runtime 多日 lane 只放一個部位，先到先贏），這是執行層問題，不影響研究。
- V1 事前預期：**低**。夜盤成交量在 2024 年後明顯放大（夜盤占比上升），分位用滾動 60 夜可部分抵消趨勢。它的價值是把台灣本土清單裡最後一個「未測且可凍結」的想法關掉。
- 看結果後不改分位（0.90）、回看夜數（60）、持有 session 數（H1 固定 2）、停損或方向；不試「休市前兩日」、不試 0.80、不試做多版本。
- 兩個候選都不使用 Regime；不重新定義 Regime。

## 4. 設計（最小必要）

### 4.1 H1：`tx-daily-event-multiday` family `pre_holiday`

- `parameters` 剛好含：`event_family: pre_holiday`、`direction: long`、`entry_day: last_trading_day_before_weekday_closure`、`exit_trading_days_after_reopen: 1`、`protective_stop_points: 380`、`minimum_trading_days_to_expiry: 3`。
- 休市判定：交易日 D 與下一個交易日 D' 之間，若存在任一日期為週一至週五且不是交易日，D 為事件日。資料最後一日無法判定，`undecidable_at_data_end: true`（同 `turn_of_month`）。
- 其餘（進場、出場、停損、換約、到期、截斷）沿用 1.1.0 共用規則；Engine 版本 1.2.0；`CLI.md` 補契約。
- Golden Tests：一般週五（下週一是交易日）零曝險；週五且下週一休市→週五 open 進場、下週二 close 出場；週三休市→週二 open 進場、週四 close 出場；連續多日休市只算一個事件；中間 low 觸及停損→當日停損價出場、跳空低開→open 出場；視窗內換約不進場；資料末日 `undecidable_at_data_end`。

### 4.2 V1：`tx-prior-day-session-feature-intraday` 夜盤特徵

- 新增 `feature_session: night`（預設 `day`，既有假說不受影響）：特徵來自 FinMind 逐筆聚合夜盤分鐘棒 `FuturesKbars1mFromTick/night/<TX|TMF>/`，只接受 Manifest 標為完整（840 根，含補前收列）的夜盤；夜盤日期是 15:00 開盤那天，對應的執行日盤是**下一個交易日**（週五夜盤→下週一日盤）。
- 新增 family `volume_burst`：`lookback_sessions: 60`、`volume_percentile: 0.90`（嚴格小於比例 ≥0.90，與 P1 同一分位語義）、`price_filter: close_below_open`、`direction: short`、`protective_stop_points: 380`、`exit: session_close`。
- 不完整夜盤、歷史不足、夜盤與日盤近月契約不一致、到期日前一日（13:30 停止交易）皆現金並記 `events_skipped`。
- Golden Tests：量未達分位→現金；達分位但 close ≥ open→現金；達分位且價跌→08:46 open 做空、13:43 歸零；380 點停損優先；歷史 59 夜→現金並記 `lookback_history_insufficient`；不完整夜盤→現金；夜盤分位只用更早的 60 夜不含當夜；週五夜盤對應週一日盤。

### 4.3 寫回與分流

同批次 2～4：研究機 run-tool（新資料需一次新的 research-export，含夜盤棒）、Run 進 Development 試驗紀錄（research-import）、結論與散戶門檻分級寫研究週期目錄；存活者由 Owner 決定是否進暫定准入備選。FinMind 衍生棒與日線代理停損都不能作准入證據（E1 先例：進 Paper 前在 Development 用正式資料重跑一次）。

## 5. 不納入

- 任何 Strategy 升級、准入、Paper 切換、Release；Regime 定義修改；參數搜尋。
- 券商成交量機制、結算週前段、E1 的 TX 版本。
- 本批次不回補新資料；夜盤棒以 Development 現有資料為準，research-export 時一併帶到研究機。

## 6. 需要 Owner 決定

- **D1 本 PR 合併＝核准 H1 與 V1 兩個候選與兩個 Engine 擴充**。只想先跑 H1（零新資料依賴、事件最多、今天就能有結果）請在串裡說「只跑 H1」，我會把 V1 改成 Idea 記錄。
- **D2 評估結束日**固定 2026-10-28（同批次 1～4）。

## 7. 驗證

- 兩個 Engine 擴充的 Golden Tests（§4.1、§4.2）全綠；`python -B -m unittest tools.backtest.tests.test_backtest_cli`、`python -B -m unittest discover -s tests/harness`、`go test ./tests/repositoryhygiene/...`。
- 假說與 Config 在 Engine 合併後、看結果前另一個 commit 凍結（同批次 3、4 做法）。
- 不碰 Risk、Broker、Execution、Paper 控制程式，不跑 `safety-reviewer`。

## 8. 估工

- H1：Engine family 與測試約 2 小時；export＋Run＋結論約 1.5 小時。核准當天完成。
- V1：Engine 擴充與測試約半個工作天；Run 與結論半天。
- 研究機費用：約 3 小時開機。

## 9. Rollback

研究只產生證據。兩個新 family 預設不啟用、只由凍結假說指名；要撤回就刪 family 與假說檔。刪研究機批次與 S3 暫存即可；不動 Paper。
