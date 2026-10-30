# 方案：研究批次 2（Bear 覆蓋重算、Bull 開盤區間突破新假說）

狀態：**待核准**（合併本 PR 即核准批次 2 的範圍與兩個候選；不授予任何 Strategy 升級、Paper、Risk、Broker 或 Live 權限）。

來源：2026-10-30 Owner 在專案聊天問「我們不是要研究策略嗎 怎麼感覺沒在動」。批次 1（`workspace/plans/2026-10-30-bull-bear-day-strategy-research.md`）的 B1 已關閉（`research-20261030-bull-bear-day-candidates/conclusion-b1.yaml`，weak_or_sparse），S1 等 FinMind 分鐘棒回補（另一工作串，預計今晚完成）。本方案讓研究在 S1 之外有第二條線可以走，並把 Bull 日盤的缺口變成一個可凍結、可否定的新假說。

## 1. 目標與完成條件

一句話目標：在不改 Paper／Live 的前提下，用 Development 補齊的 FinMind 日頻資料重算 Bear continuation 候選的 Coverage 並對通過者各跑一次探索損益，同時用新的分鐘棒資料集對一個事前凍結的 Bull／Bear「開盤區間突破」假說跑一次 TX 發現與 TMF 轉移；每個 Run 都有 run_id、Config 與假說 SHA、三分類結論。

可觀察的完成條件：

1. Development `market data status` 顯示 `TXO-OPTION-DAILY`、`TAIWAN-FOUR-DIGIT-WEAK-CLOSE-BREADTH`、`TAIWAN-MARKET-CAP-NARROW-LEADERSHIP` 覆蓋到 2026-10-28（§4.1）。
2. C1 的每個候選有一筆 `backtest coverage` 結果（通過／不通過與觀察數）；通過者各有 baseline（6 點）與 stress（8 點）一次探索 Run，寫回 Development 試驗紀錄。
3. C2 的 Engine 有 Golden Tests（§7），假說與 Config 在看任何結果前 commit；TX 發現 Run 與（若存活）TMF 轉移 Run 各一次。
4. 結論寫進 `workspace/research/cycles/research-20261031-batch-2/`，分類依 `rules/research-sample-recency.md`（exploratory_negative／weak_or_sparse／promising_unqualified）。
5. 每次對 Paper 主機下指令前後 `status` 的 timers、Gate、容器健康不變；FinMind 同步只在日盤之外、且不與分鐘棒回補同時執行（`run-tool` 一次只跑一個，否則 `recovery_control_busy`）。

## 2. 已知事實（2026-10-30 以 Repo 查證）

| 事實 | 來源 |
| --- | --- |
| Bear continuation 候選在 2025-08-19 前因樣本不足被擋在 Coverage：TXO 下檔偏斜（需 total 100、short 100、兩段 OOS 各 40 筆；1,532/1,538 日有配對報價）、ATM 隱含波動、四碼弱勢收盤廣度、市值相對廣度；都是 `rejected_coverage_insufficient`／`before_performance`，不是績效否定 | `research-20260825-finmind-txo-downside-skew/conclusion.yaml`、`research-20260825-txo-atm-implied-move-bear-continuation`、`research-20260824-finmind-weak-close-breadth`、`research-20260825-finmind-market-cap-relative-breadth-bear-continuation` |
| Market CLI 已能同步這些資料集：`option-daily`（TXO-OPTION-DAILY）、`weak-close-breadth-four-digit`、`market-cap-narrow-leadership`、`institutional-derivatives`（TX-INSTITUTIONAL）等；Development container 掛 FinMind token、有網路 | `tools/market/CLI.md` 12–47 行；`internal/papercontrol/container.go` |
| Development 目前只有 TX 日線、TMF 日線、融券餘額與（回補中的）FinMind 分鐘棒；TXO、廣度、法人都 `data_unavailable` | 2026-10-30 14:48 `market data status`；記憶 |
| 開盤 15 分鐘「衝擊」的 Bull-long／Bear-short specialist 在 TX 2020–2023 發現階段否定（Bull 13 筆 −663 點；Bear 18 筆 +157 點，拿掉最大贏家 +36），開盤 VWAP 的 Bull 版也否定；Bear VWAP 是唯一正向線索（S1） | `research-20260813-regime-gated-opening-impulse/conclusion.yaml`、`research-20260825-tx-regime-opening-vwap-acceptance` |
| `tx-same-day-opening-intraday` Engine 支援 opening impulse、opening range close location、opening volume expansion、failed opening drive 四種 family，但**沒有**「區間形成後價格突破區間邊界才進場」的 family | `tools/backtest/CLI.md` 773 行附近 |
| FinMind 衍生分鐘棒只算探索證據；`--minute-source finmind-tick` 只接受 `--hypothesis-file` | `workspace/decisions/2026-10-30-finmind-tick-minute-bars.md` D1 |
| 台灣本土想法清單裡未測且可凍結的四個想法中，開盤 10 分 K 突破（vocus Kane TXF01）是唯一有 Bull 方向的；結算日尾盤、夜盤爆量做空需另寫 Engine 或夜盤分鐘棒 | `/mnt/project-files/research/2026-10-30-taiwan-local-strategy-ideas.md` §三 |
| 研究漏斗：每批次 ≤15 個 Idea、≤2 個正式候選；同一凍結假說＋資料版本只跑一次；不搜參數 | 批次 1 方案 §3；`rules/research-sample-recency.md` |

## 3. 候選（看結果前固定）

| # | 候選 | 類型 | 需要 | 判定依據 |
| --- | --- | --- | --- | --- |
| C1 | **Bear continuation Coverage 重算**：TXO 下檔偏斜、TXO ATM 隱含波動、四碼弱勢收盤廣度、市值相對廣度 Bear continuation，用各自已凍結的假說與 Config，評估延到 2026-10-28 | 不寫程式；補資料＋跑既有 coverage-only Engine | §4.1 的三個資料集 | Coverage 門檻沿用各週期原值；通過者各跑 baseline／stress 一次（`exploratory_only`）。四個裡最多選 2 個進正式候選，**選擇只看 Coverage 觀察數、不看損益** |
| C2 | **開盤區間突破 Regime specialist**（新 Engine）：前一完成日 Regime 為 Bull 時，08:46–09:00 的 15 根分鐘棒形成區間；09:01 起第一根 close 嚴格高於區間高點時下一根 open 做多；Bear 時對稱做空；停損＝區間另一側或 380 點取近者；11:30 前未觸發則當日放棄；13:43 歸零 | 新 Engine family（在 `tx-same-day-opening-intraday` 加 `opening_range_breakout`）＋Golden Tests | TX 分鐘棒 2021～（FinMind 衍生，回補中）、TMF 分鐘棒 2024-07～ | TX 發現 2021-01-04～2024-12-31 一次（6 點）；存活門檻事前固定：成本後為正、≥40 趟、拿掉最大贏家仍為正、兩個方向分開看；存活才跑 TMF 轉移 2024-07-30～2026-10-28 一次 |
| — | 結算日 13:00–13:30 尾盤行為、夜盤爆量做空、大額交易人遠月／COT | Idea 記錄，不在本批次 | 新 Engine／夜盤分鐘棒／大額交易人資料 | 留批次 3 |
| — | B2 多日 Bull 趨勢 | 不是研究題 | Runtime／Release | 另案（`paper-ops`） |

事前聲明：C1 的四個假說與 C2 的 Bull／Bear 兩方向合計 6 個 Idea；正式候選 ≤2（C1 取 Coverage 最高的至多 2 個，C2 的 TMF 轉移只有存活才算）。C1 的 TXO 與廣度歷史已被 2026-08 週期看過，`evaluation_use` 固定 `exploratory_only`；C2 是新家族，TX 2021–2024 為發現樣本，2025-01-02 之後只在轉移 Run 看一次，不另留封存（研究機證據一律探索，正式證據靠前瞻 Paper）。看結果後不改門檻、方向、觀察窗口或停損。

## 4. 設計（最小必要）

### 4.1 資料補齊（Agent 在 Development 執行）

- `run-tool` 跑 `market data sync --source finmind`：`option-daily`（TXO-OPTION-DAILY，2019-01-02～2026-10-28，依 CLI 限制分段）、`weak-close-breadth-four-digit`、`market-cap-narrow-leadership`（兩者 2019-01-02～2026-10-28，分段）。每段前後核對 `data_start/data_end`。
- 只在日盤之外（台北 14:30 後或 08:00 前）且分鐘棒回補不在跑的時候；任一段失敗就停下回報，不重送。
- 不碰 Paper workspace；不改 Paper 的每日同步清單。

### 4.2 C1

- 直接用各週期已凍結的假說與 Config，只新增一份把 `evaluation_end_date` 延到 2026-10-28 的 Config（其他欄位逐字相同），commit 後才跑。
- `backtest coverage` 四個都跑；通過者在研究機 `run-tool` 跑 baseline／stress 各一次（資料經 `research-export → sync-data`）；結果 `upload-runs → research-import`。

### 4.3 C2

- 在 `tools/backtest/lib` 的同日開盤 Engine 加 `opening_range_breakout` family：`range_minutes=15`（08:46–09:00）、`trigger=close_strictly_outside_range`、`entry=next_bar_open`、`latest_trigger=11:30`、`stop=min(range_opposite_side, 380 points)`、`exit=13:43`、Regime Gate 沿用現有 Bull-long／Bear-short 契約。所有參數寫在凍結假說，不開參數旋鈕。
- 假說檔 `hypotheses/tx-opening-range-breakout-regime-specialist-0.1.0.yaml`（TX 發現）與 `tmf-…-0.1.0.yaml`（轉移，`--minute-source finmind-tick`）、Config 各一份 6 點／8 點，看結果前 commit。
- Engine 版本號加一，`tools/backtest/CLI.md` 補契約；Golden Tests 見 §7。

### 4.4 寫回與分流

同批次 1：Run 進 Development 試驗紀錄；結論與摘要寫研究週期目錄；值得升級者由下一批次在 Development 以 Shioaji 分鐘資料凍結重跑（FinMind 衍生棒不能作准入證據）。

## 5. 不納入

- 任何 Strategy 升級、准入、Paper 切換、Release。
- Go Runtime 支援、Risk CLI 接受 FinMind 衍生證據。
- 夜盤分鐘棒、結算日尾盤 Engine、大額交易人資料（批次 3）。
- 參數搜尋、改執行時間、改停損；C2 的區間長度 15 分鐘與 11:30 截止是事前固定值，不試 10／30 分鐘。

## 6. 需要 Owner 決定

- **D1 要不要寫 C2 的新 Engine**：(a) 寫（約 1 個工作天，含測試），這是目前唯一可凍結的 Bull 日盤新假說，但同家族（開盤衝擊、開盤 VWAP）過去都否定，我對它存活的預期低；(b) 不寫，Bull 日盤正式宣告零候選，Bull 只走 B2 多日路線，工程量放到 B2 的 Runtime。建議 (a) 但排在 S1 與 C1 之後；如果你覺得 Bull 日盤不值得再花一天，選 (b) 我也同意。
- **D2 C1 的資料補齊**：在 Development 對 FinMind 發約數十次請求（sponsor 額度足夠），約 1 小時，日盤外執行。不補就 C1 不能跑。建議：補。
- **D3 批次 2 的評估結束日**：固定 2026-10-28（與批次 1 一致，最後未看樣本改為前瞻 Paper 觀察）。不同意就固定 2025-08-19。

## 7. 驗證

- C2 Golden Tests：區間內不觸發、09:01 後首次 close 突破才下一根 open 進場、11:30 後不進場、停損取較近者、同根碰停損與目標時停損優先、Sideway／uncertain／反向 Regime 零曝險、13:45 收盤部位為零、不使用當日 Regime 或未來資料、TXFR2 不進訊號。
- `python -B -m unittest tools.backtest.tests.test_backtest_cli`、`python -B -m unittest discover -s tests/harness`、`go test ./tests/repositoryhygiene/...`。
- 每個 Run 的研究週期紀錄含 run_id、Config 與假說 SHA、成本、往返數、方向別損益、拿掉最大贏家後損益、零隔夜檢查。
- 不碰 Risk、Broker、Execution、Paper 控制程式，不跑 `safety-reviewer`。

## 8. 估工

- C1：資料補齊約 1 小時（日盤外）、Coverage 與 Run 約 1 小時、結論半小時。可在 S1 之前或之後做，與分鐘棒回補錯開。
- C2：Engine 與測試約 1 個工作天；Run 與結論半天。等 TX 分鐘棒回補完成。
- 研究機費用：按開機時數，約 2～3 小時。

## 9. Rollback

研究只產生證據。C2 的新 family 預設不啟用、只由凍結假說指名；要撤回就刪 family 與假說檔。刪研究機批次與 S3 暫存即可；Development 試驗紀錄 append-only 保留；不動 Paper。
