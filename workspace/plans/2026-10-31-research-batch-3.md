# 方案：研究批次 3（不依賴 Bear regime）

狀態：**待核准**（合併本 PR 即核准批次 3 的範圍與兩個候選；不授予任何 Strategy 升級、Paper、Risk、Broker 或 Live 權限）。

來源：2026-10-31 Owner 在專案聊天拍板「好的不要依賴bear regime研究」，並說不重新定義 Regime。背景是批次 2 的結論：TX 日線 Regime 自 2025-05-29 起沒有再出現 Bear，四個 Bear continuation 候選 14.5 個月零新事件、S1 Bear VWAP 17 個月零出手（`workspace/research/cycles/research-20261031-batch-2/conclusion-c1.yaml`）。本批次只提不吃 Regime 門的假說。

## 1. 目標與完成條件

一句話目標：在不改 Paper／Live 的前提下，用已回補的 FinMind 衍生分鐘棒，對兩個事前凍結、不綁 Regime 的日內假說各跑一次 TX 發現與（存活時）TMF 轉移，並以 Owner 2026-10-30 定的散戶門檻（`backtest retail-gates`）分級。

可觀察的完成條件：

1. N1 的 TX 發現 Run（6 點、8 點各一次）有 run_id、假說與 Config SHA；兩個方向分開套用散戶門檻；存活方向才跑 TMF 轉移一次。
2. N2 的 Engine family 有 Golden Tests（§7），假說與 Config 在看任何結果前 commit；TX 發現 Run 與（若存活）TMF 轉移 Run 各一次。
3. 結論寫進 `workspace/research/cycles/research-20261031-batch-3/`，含 `owner_evaluation_standard_20261030` 分級；正式候選 ≤2。
4. 每完成一個候選就在工作串回報一次（Owner 2026-10-30 要求研究持續有進度）。
5. 不碰 Paper 主機的交易容器；研究機只跑 run-tool，結束後清批次與 S3 暫存。

## 2. 已知事實（2026-10-31 以 Repo 查證）

| 事實 | 來源 |
| --- | --- |
| `tx-same-day-opening-intraday` 3.6.0 的 Regime Gate 是**可選**的：假說不帶 `regime_spec` 與 `regime_eligibility` 時，依突破方向直接做多或做空，不經任何 Regime | `tools/backtest/bin/backtest.py` `run_same_day_opening_intraday`（eligibility 為 None 時 position 直接取訊號方向）；`tools/backtest/CLI.md` 「可選擇綁定…Regime Specification」 |
| 批次 2 的 C2（Bear／Bull 各自綁 Regime 的開盤區間突破）在 TX 2021–2024 兩方向都未存活；結論寫「再提此家族需新機制而非調參」 | `research-20261031-batch-2/conclusion-c2.yaml` |
| 台灣本土想法清單中未測且可凍結、不靠 Regime 的只有：結算日 13:00–13:30 尾盤行為、夜盤爆量做空、大額交易人 COT 正規化、開盤 10 分 K 突破 | `/mnt/project-files/research/2026-10-30-taiwan-local-strategy-ideas.md` §三 |
| FinMind 衍生分鐘棒只有日盤 08:46–13:45，**沒有夜盤**；Shioaji 夜盤分鐘棒需正式行情登入、每次 30 日回補。到期日（第三個週三）R1 用到期月到 13:30，13:31 起換次月 | `tools/market/CLI.md` 325–340 行 |
| 期交所大額交易人資料只有「所有契約」口徑，沒有遠月拆分 | `tools/market/CLI.md` 422 行 |
| TX 分鐘棒 2021-01-04～2026-10-28 內有 70 個月結算日（2021–2024 共 48；2024-07-30 起 27） | 第三個週三計算 |
| Owner 散戶門檻：交易 ≥12 筆過關（8–11 標證據偏少，<8 只當線索）；擋人關卡＝總損益 >0、成本加倍仍 >0、拿掉最大一筆仍 >0；PF、MDD、bootstrap、OOS/IS Sharpe 只揭露 | `backtest retail-gates`（main baca402）；記憶 |
| 研究漏斗：≤15 Idea、≤2 正式候選；同一凍結假說＋資料版本只跑一次；不搜參數 | `.claude/skills/strategy-research/references/funnel.md` |

## 3. 候選（看結果前固定）

| # | 候選 | 類型 | 需要 | 判定依據 |
| --- | --- | --- | --- | --- |
| N1 | **開盤區間突破（無 Regime）**：08:46–09:00 區間；09:01 起第一根 close 嚴格高於區間高點→下一根 open 做多、嚴格低於區間低點→做空；停損＝區間另一側或 380 點取近者；11:30 前未觸發放棄；13:43 歸零。規則與 C2 逐字相同，**只拿掉 Regime 門**，兩方向在同一假說內 | 不寫程式；既有 Engine 3.6.0 | TX／TMF 分鐘棒（已有） | TX 發現 2021-01-04～2024-12-31 一次；兩方向分開套散戶門檻；存活方向才跑 TMF 轉移 2024-07-30～2026-10-28 一次 |
| N2 | **結算日尾盤延續**：只在月結算日（第三個週三，遇假日依已驗證日曆順延）；以 13:00 收盤價相對 08:46 開盤價的方向為訊號（相等不做）；13:01 open 進場到期月 R1，保護停損 380 點，13:30 那根 close 歸零（到期月 13:30 停止交易） | 在 `tx-same-day-opening-intraday` 加 `settlement_day_closing_continuation` family 與 `trading_day_filter: monthly_settlement_day`；Golden Tests | TX／TMF 分鐘棒（已有） | TX 發現 2021-01-04～2024-12-31（48 個結算日）一次；過散戶門檻才跑 TMF 2024-07-30～2026-10-28（27 個）一次 |
| — | 夜盤爆量做空 | Idea 記錄 | 夜盤分鐘棒（缺） | 留到有夜盤分鐘棒 |
| — | 大額交易人 COT 正規化 | Idea 記錄 | `large-trader-open-interest` 資料回補＋新 family | 批次 4 候補；同家族 6 個假說曾零合格，預期低 |
| — | 大額交易人遠月拆分 | 不可行 | 期交所無遠月口徑 | 不納入 |
| — | 開盤 10 分 K 突破（vocus TXF01） | 已由 N1 覆蓋 | — | 與 N1 同家族，不另測 |

事前聲明：

- Idea 共 6 個，正式候選 N1、N2 兩個。
- N1 與 C2 的關係：C2 結論說「需新機制而非調參」；拿掉 Regime 門不是調參，而是回應 Owner「不靠 Bear regime」的新框架，但同一批 2021–2024 分鐘資料已被 C2 看過（Bear／Bull 子集），`evaluation_use` 固定 `exploratory_only`。**事前預期：低**；C2 的 Bear 子集只靠 2022 撐、Bull 子集三年皆負，無門版本很可能也是負的。它的價值是便宜地把「開盤區間突破在 TX 到底有沒有 Edge」這個問題關掉。
- N2 事前預期：中低。民間「拉尾盤／殺尾盤」說法常見但沒有公開回測；每月只有一次事件，48 個結算日剛好過散戶門檻的 ≥12 筆。
- 結算價是 13:00–13:30 現貨指數每筆成交價算術平均，與期貨 13:30 那根 close 不同；N2 用期貨 close 出場是保守近似，寫入結論揭露。
- 看結果後不改門檻、方向、觀察窗、截止時間或停損；不試 10／30 分鐘區間、不試 12:30 或 13:15 觸發。

## 4. 設計（最小必要）

### 4.1 N1

- 假說 `hypotheses/tx-opening-range-breakout-unconditional-0.1.0.yaml`（無 `regime_spec`／`regime_eligibility`）與 `tmf-…-0.1.0.yaml`；Config 各一份 6 點／8 點（`configs/n1-*`）。本 PR 一起凍結。
- 研究機 run-tool，資料用新的 Development 全量快照（research-export）。

### 4.2 N2

- `tools/backtest/bin/backtest.py` 同日開盤 Engine 加 family `settlement_day_closing_continuation`：`observation_minutes=255`（08:46–13:00）、訊號＝sign(13:00 close − 08:46 open)、`entry=next_bar_open`（13:01）、`stop=protective_points`（380）、`exit={fixed_time_close, 13:30}`；新增可選 `trading_day_filter: monthly_settlement_day`（用已驗證交易日曆的第三個週三順延規則），非結算日固定現金並記錄 `trading_day_filter_cash_observations`。Engine 版本 3.7.0，`CLI.md` 補契約。
- 假說與 Config 在 Engine 合併後、看結果前另一個 commit 凍結。

### 4.3 寫回與分流

同批次 2：Run 進 Development 試驗紀錄（research-import）；結論與散戶門檻分級寫研究週期目錄；存活者由 Owner 決定是否進暫定准入備選（S1 先例）。FinMind 衍生棒不能作准入證據。

## 5. 不納入

- 任何 Strategy 升級、准入、Paper 切換、Release；Regime 定義修改。
- 夜盤分鐘棒回補、大額交易人資料回補（批次 4 再議）。
- 參數搜尋。

## 6. 需要 Owner 決定

- **D1 本 PR 合併＝核准 N1 與 N2 兩個候選**。只想先跑 N1（零程式、今天就有結果）請在串裡說「只跑 N1」，我會把 N2 改成 Idea 記錄。
- **D2 評估結束日**固定 2026-10-28（同批次 1、2）。

## 7. 驗證

- N2 Golden Tests：非結算日零曝險；結算日 13:00 收盤等於開盤時現金；多／空映射；13:01 open 進場；380 點停損優先於 13:30 歸零；13:30 收盤部位為零；不使用 13:01 以後資料形成訊號；到期日 R1 的 13:31 換約列不進入部位；TXFR2 不進訊號。
- `python -B -m unittest tools.backtest.tests.test_backtest_cli`、`python -B -m unittest discover -s tests/harness`、`go test ./tests/repositoryhygiene/...`。
- 不碰 Risk、Broker、Execution、Paper 控制程式，不跑 `safety-reviewer`。

## 8. 估工

- N1：export＋sync 約 20 分鐘、Run 約 10 分鐘、結論半小時。核准當天完成。
- N2：Engine 與測試約半個工作天；Run 與結論半天。
- 研究機費用：約 2 小時開機。

## 9. Rollback

研究只產生證據。N2 的新 family 預設不啟用、只由凍結假說指名；要撤回就刪 family 與假說檔。刪研究機批次與 S3 暫存即可；不動 Paper。
