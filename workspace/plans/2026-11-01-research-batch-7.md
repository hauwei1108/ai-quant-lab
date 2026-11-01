# 方案：研究批次 7（不綁 Regime 的通道突破趨勢；夜盤美股開盤後順勢）

狀態：**待核准**。合併本 PR 即核准批次 7 的範圍、兩個候選與 Research Context；不授予任何 Strategy 升級、Paper、Risk、Broker 或 Live 權限。

來源：批次 6 收尾後，Owner 2026-11-01 18:40 問「還有什麼策略可以研究的」。我提了四個只用現有資料的方向，Owner 19:07 在決策卡選「趨勢跟隨 + 夜盤美股開盤順勢」。

## 1. 目標與完成條件

一句話目標：在不改 Paper／Live 的前提下，對兩個事前凍結、不綁 Regime 的候選各跑一次 TX 發現；TX 存活才跑一次 TMF 轉移；用 Owner 2026-10-30 的散戶門檻（`backtest retail-gates`）分級。兩個候選是：
- T1：日線多日通道突破做多。
- N1：夜盤在美股開盤後一小時的順勢單。

可觀察的完成條件：

1. `tx-daily-event-multiday` 新增 family `channel_breakout`（§4.1），新增研究 Engine `tx-night-us-open-continuation-intraday`（§4.2），兩者各有 Golden Tests。T1、N1 的假說與 Config 在看任何結果前，另以一個 commit 凍結。
2. T1、N1 各有 TX 發現 Run，成本每邊 6 點、8 點各跑一次；通過散戶門檻的才各跑一次 TMF 轉移。
3. 結論寫進 `workspace/research/cycles/research-20261101-batch-7/`，含 `owner_evaluation_standard_20261030` 分級；正式候選 ≤2。
4. 每完成一個候選就在工作串回報一次。不碰 Paper 交易容器；研究機只跑 run-tool，結束後清掉批次與 S3 暫存。
5. 不需要新資料：只用 Development 現有的 TX／TMF 日線、TX／TMF 夜盤分鐘棒與 US-RISK。

## 2. 已知事實（2026-11-01 以 Repo 與資料盤點查證）

| 事實 | 來源 |
| --- | --- |
| 趨勢跟隨在 Repo 只測過**綁 Bull Regime 的 20/120 日均線**版本：TX 2005–2026 共 208 筆，+23,412 點，拿掉最大一筆後 +18,799，但 2012–2018 這段 −2,861；TMF 只有 11 筆，判轉移不足。後續 Paper 版（0915）只剩 1 筆完整交易，不能宣稱 Edge | `research-20260815-bull-slow-trend-transfer/conclusion.yaml`；`research-20260915-bull-trend-paper-stop/conclusion.yaml` |
| 綁 Bull 的版本在 2025-05-29 後仍可用（Bull 還在），但 Owner 2026-10-31 定過新研究不依賴 Regime；Repo 沒有任何不綁 Regime 的通道（N 日高低點）突破假說 | 批次 4、5 方案；`workspace/research/cycles/` 全文搜尋 |
| 美股與台指的關聯測過的有：隔夜跳空的開盤反應（0813 否定）、Nasdaq 領先轉移（0813 否定）、global risk 夜盤反應（0812）、TX–US drift gate（0829 只凍結，未跑）、V1 夜盤爆量做空（批次 5 否定）。全部用日線或日盤分鐘棒；**沒有任何一個用夜盤分鐘棒看美股開盤當下的走勢** | 對應週期結論 |
| Development 現有：TX 日線 2017-01-03 起；TMF 日線 2024-07-29 起；夜盤分鐘棒 TX 2021-01-04～2026-10-29 共 1,395 夜（排除 16 夜）、TMF 2024-07-29 起共 547 夜（FinMind 逐筆聚合，探索上限）；US-RISK 美股收盤 2017-01-03～2026-10-28 | `workspace/research/data-inventory-2026-10-31.md`；main 3247b2f |
| 美股現貨 09:30（紐約）開盤，換成台北時間：夏令時間（3 月第二個週日到 11 月第一個週日）是 21:30，冬令時間是 22:30 | 美國夏令時間規則（2007 年起） |
| 夜盤分鐘棒以開盤的日曆日為鍵（`session_open_calendar_date`），15:00 到隔天 05:00 | `load_minute_market(session="night")` |
| `tx-daily-event-multiday` 同時只持一個部位；380 點保護停損以日線 high／low 判定，跳空時以 open 成交；固定窗內若換約就不進場 | `tools/backtest/CLI.md` |
| Paper 多日 lane 最多 1 口、最長 20 個交易日，目前由 E1 使用；夜盤 lane 每策略計畫虧損 4,000 | 記錄於 `rules/tmf-multi-day-paper-1.2.0.yaml`、PR #176 |
| 散戶門檻有四個擋人關卡，其餘只揭露：<br>• 交易筆數：≥12 筆過關，8～11 筆算證據偏少，<8 筆只算線索<br>• 總損益 >0<br>• 成本加倍後 >0<br>• 拿掉最大一筆後 >0 | `backtest retail-gates`（main baca402） |

## 3. 候選（看結果前固定）

| # | 候選 | 規則 | 期間 |
| --- | --- | --- | --- |
| T1 | **通道突破做多**（55／20 日，不綁 Regime） | **進場**：交易日 D 的 TX R1 日盤收盤 > 前 55 個交易日（不含 D）的日盤最高價時，D+1 日盤 open 做多 R1。<br>**出場**取最早發生者：<br>① 某日收盤 < 前 20 個交易日（不含當日）最低價 → 次一交易日日盤 open 出場（`channel_exit`）<br>② 持有滿 20 個交易日 → 第 20 日日盤 close 出場（`max_holding_exit`）<br>③ 距最後交易日 ≤3 個交易日 → 當日日盤 close 出場（`expiry_safety_exit`）<br>④ 380 點保護停損。<br>**進場限制**：進場日距到期必須 >3 個交易日；持倉中出現的新訊號不計；出場後要等下一次新突破才再進場。只做多 | TX 發現 2017-03-27～2024-12-31（前 55 個交易日暖機）；TMF 轉移 2024-07-30～2026-10-28，訊號仍用 TX R1 |
| N1 | **夜盤美股開盤後順勢** | **訊號**：夜盤日曆日 D 是美股交易日（US-RISK 有 D 這一列）時，取美股開盤時刻 U（夏令 21:30／冬令 22:30）。參考價 = U 前一根（U−1 分）分鐘棒 close，觀察價 = U+59 分那根 close，r = 觀察價 ÷ 參考價 − 1。\|r\| 在前 60 個有效夜晚 \|r\| 的分位 ≥0.70（嚴格小於比例）時，下一根（U+60 分）open 順 r 的方向進場；r = 0 為現金。<br>**出場**：夜盤最後一根（04:59）close 歸零；380 點保護停損，同根碰停損時停損優先，跳空以 open 成交。<br>**無訊號**：美股休市夜、或 U−1 到 U+60 任一根缺棒的夜晚。多空都做 | TX 發現 2021-01-04～2024-12-31（前 60 個有效夜晚暖機）；TMF 轉移 2024-07-29～2026-10-28，訊號用 TX 夜盤分鐘棒，執行用 TMF 夜盤分鐘棒 |
| — | 週三週選結算效應 | Idea 記錄。弱先驗，沒有數字 | 不佔正式名額 |
| — | 美股隔夜漲跌對隔天日盤 | Idea 記錄。0813 相近版本已否定 | 不佔正式名額 |

事前聲明：

- **T1 事前預期：中。**
  - 機制：台股長期偏多，大波段起漲時常創 55 日新高，順勢持有到跌破 20 日低點或換月為止。
  - 參數用通道突破最常見的 55／20 日，沒有在本 Repo 調過。不用 20/120 均線，避免沿用 Bull 版的結果，算是「救援」。
  - 只做多：Repo 內 Bear 做空沒有 Edge，Owner 也要求不依賴 Bear。
  - 弱點：交易筆數少，預估 TX 8 年約 30～50 筆；換月會強迫出場，切斷長波段；與 E1 搶多日 lane 那 1 口。
- **N1 事前預期：低到中。**
  - 機制：美股開盤後第一個小時是全球資訊集中消化的時段。台指夜盤在這段的方向若明顯，常延續到美股收盤附近，也就是台北 04:00～05:00。
  - Repo 沒測過這個時點。文獻有美股「開盤半小時預測收盤半小時」的日內動能（Gao et al. 2018，JFE），但對象是 SPY，不是台指夜盤。
  - 弱點：夜盤分鐘棒是 FinMind 逐筆聚合，只能算探索證據；冬令與夏令的訊號時點差 1 小時。
- **看結果後不改**：通道長度（55／20）、持有上限（20）、分位門檻（0.70）、觀察長度（60 分）、回看長度（60）、停損、方向。
  - T1 不試做空、不試綁 Regime。
  - N1 不試固定 21:30（不分冬夏令）的版本。
- 兩個候選都不使用 Regime，也不重新定義 Regime。

## 4. 設計（最小必要）

### 4.1 T1：`tx-daily-event-multiday` family `channel_breakout`（Engine 1.4.0）

- **`parameters` 剛好含**：
  - `event_family: channel_breakout`
  - `direction: long`
  - `entry_channel_sessions: 55`
  - `exit_channel_sessions: 20`
  - `maximum_holding_trading_days: 20`
  - `protective_stop_points: 380`
  - `minimum_trading_days_to_expiry: 3`
- **與其他 family 的差異**：這是第一個可變長度持有的 family。
  - 出場依 §3 的四種方式，以先觸發者為準。
  - 同日多種出場同時發生時，順序固定為：停損 → 到期安全 → 持有期滿。`channel_exit` 是次日 open 出場，不會與同日其他出場衝突。
  - 換約只透過「距到期 ≤3」強制出場，不會發生持倉中換約。
  - 其他 family 的固定窗語義不變。
- **計算範圍**：通道最高、最低只用 D 之前已完成的日盤列；R1 換月的價格跳動照實計入通道，結論揭露。
- **評估窗截斷**：評估窗結束時仍持倉，沿用 1.1.0 的 `evaluation_window_truncated`，不計入損益。
- **Golden Tests** 涵蓋：
  - 收盤剛好等於 55 日高點 → 不進場
  - 嚴格高於 → D+1 open 進場
  - 跌破 20 日低點 → 次日 open 出場
  - 持有滿 20 日 → close 出場
  - 距到期 ≤3 → 當日 close 出場
  - 進場日距到期 ≤3 → 不進場
  - 持倉中的新突破不計
  - 同日停損優先
  - 跳空越過停損以 open 成交
  - 歷史不足 55 日 → 無訊號
  - 帶 `regime_spec` → 拒絕
- **文件**：`CLI.md` 補契約。

### 4.2 N1：新研究 Engine `tx-night-us-open-continuation-intraday`

- **模組**：`tools/backtest/lib/night_us_open_intraday.py`。
  - 輸入：TX 夜盤分鐘棒（`load_minute_market(..., session="night")`，`--minute-source finmind-tick`）、執行商品的夜盤分鐘棒，以及 US-RISK 的日期集合（只當美股交易日曆用，不讀價格）。
- **`parameters` 剛好含**：
  - `us_open_clock: new_york_0930`
  - `observation_minutes: 60`
  - `lookback_nights: 60`
  - `magnitude_percentile: 0.70`
  - `directions: [long, short]`
  - `exit: night_session_close`
  - `protective_stop_points: 380`
- **美股開盤時刻**：依美國夏令時間規則換算台北時間，規則是 3 月第二個週日到 11 月第一個週日用 21:30，其餘 22:30。換算寫成純函式並附測試，不依賴系統時區資料庫。
- **分位**：只用更早的 60 個有效夜晚，不含當夜；訊號在 U+59 那根收完才可得，U+60 open 進場，沒有前視。
- **研究限定**：Engine 列入 `RESEARCH_ONLY_ENGINES`。Artifact 逐夜保存 `us_open_taipei`、`reference_close`、`observation_close`、`r`、分位與進出場時間。
- **Golden Tests** 涵蓋：
  - 夏令／冬令換算，含切換當週
  - 美股休市夜無訊號
  - 缺棒無訊號
  - 分位嚴格小於語義與並列
  - r 為正 → 做多、為負 → 做空、為 0 → 現金
  - 停損與跳空
  - 04:59 收盤出場
  - 歷史不足無訊號
  - TMF 執行時訊號仍讀 TX

### 4.3 寫回與分流

流程同批次 2～6：
1. Engine 進 main。
2. 假說與 Config 另一個 commit 凍結。
3. research-export → 研究機 run-tool → research-import 進 Development 試驗紀錄。
4. 結論與散戶門檻分級寫進研究週期目錄。
5. 存活者由 Owner 決定是否進暫定准入備選。

FinMind 衍生分鐘棒與日線停損代理都不能作准入證據；照 E1 先例，進 Paper 前在 Development 用正式資料重跑一次。

存活後若要上 Paper，各自還有額外工作：
- T1 要佔多日 lane，需要 Owner 決定與 E1 怎麼分。
- N1 要讓 Runtime 會算美股開盤時點的分鐘訊號，這是 Paper 程式變更，另提方案。

## 5. 不納入

- 任何 Strategy 升級、准入、Paper 切換、Release、Regime 定義修改、參數搜尋。
- T1 做空、T1 綁 Regime、20/120 均線版本。
- N1 固定時點版本、N1 的日盤延續版本。
- 週三結算、美股隔夜對日盤。

## 6. 需要 Owner 決定

- **D1 本 PR 合併＝核准** T1、N1 兩個候選、`channel_breakout` family、新研究 Engine 與本批 Research Context（`workspace/context/research-batch-7-20261101.yaml`）。
- **D2 評估結束日**固定 2026-10-28，同批次 1～6。

## 7. 驗證

- 新 family 與新 Engine 的 Golden Tests 全綠，另跑既有測試：
  - `python -B -m unittest tools.backtest.tests.test_daily_event_multiday`
  - `python -B -m unittest discover -s tests/harness`
  - `go test ./tests/repositoryhygiene/...`
- 假說與 Config 在 Engine 進 main 後、看結果前，另一個 commit 凍結。
- 不碰 Risk、Broker、Execution、Paper 控制程式，因此不跑 `safety-reviewer`。

## 8. 估工

| 項目 | 時間 |
| --- | --- |
| T1 family 與測試 | 約半個工作天 |
| N1 Engine 與測試 | 約半到一個工作天（新 Engine、冬夏令、夜盤分鐘棒） |
| Run、結論與回報 | 約 2 小時；研究機開機約 3 小時 |
| 合計 | 核准後約 1～1.5 個工作天出兩個候選的 TX 結果 |

## 9. Rollback

研究只產生證據。新 family 與新 Engine 預設不啟用，只由凍結假說指名；要撤回就刪 family、Engine 與假說檔。研究機批次與 S3 暫存刪掉即可，不動 Paper。
