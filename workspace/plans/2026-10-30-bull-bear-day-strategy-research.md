# 方案：補 Bull／Bear 行情會出手的 TMF 日盤策略（研究批次 1）

狀態：**待核准**（合併本 PR 即核准；Research Context `workspace/context/bull-bear-day-strategy-research-20261030.yaml` 隨之生效）。本檔是 plan-change 方案，只開一個研究批次；不授予任何 Strategy 升級、Paper、Risk、Broker 或 Live 權限，也不改研究證據的資格規則。

來源：2026-10-30 Owner 在工作串「Research new tradeable strategies」說「我想要開始研究可用策略了」；issue #164（Paper 名單三個策略全部只在 Sideway 出手，Bull／Bear 整天 cash）；`workspace/plans/2026-10-28-paper-portfolio-program.md` 工作項 C。

## 1. 目標與完成條件

一句話目標：在研究機上，用既有凍結規則與 Development 的資料，找出至少一個 Bull、一個 Bear 行情會出手的 TMF 日盤候選，走到「值得在 Paper 主機 Development 凍結重跑」或「淘汰並記錄原因」的明確結論。

可觀察的完成條件：

1. 本批次最多 2 個正式候選方向（漏斗上限），每個都有事前凍結的假說、樣本切分與成本，回測結果（好壞都算）寫進 `workspace/research/cycles/research-20261030-bull-bear-day-candidates/`。
2. 每個候選的結論是三者之一：`exploratory_negative`（淘汰）、`exploratory_weak_or_sparse`（保留線索）、值得進 Development 凍結重跑（下一個批次才做准入）。
3. 研究機上的 Run 經 `research-import` 回到 Development 試驗紀錄；Paper 主機的交易狀態（timers、Gate、容器）前後不變。

## 2. 已知事實（2026-10-30 查證）

| 事實 | 來源 |
| --- | --- |
| Paper 名單 3 個策略（類股相對強弱 0.1.2、公股銀行、借券費率）都是 Sideway specialist | `strategy list`、roster |
| Development 市場資料：TX 日線 2020-12-01～2026-10-28（FinMind）、借券 TAIWAN-SECURITIES-LENDING-ALL 2021-01-04～2026-10-28；**沒有 TMF 日線**；電子／金融類股總報酬、TX 法人、TXO、四碼廣度、大額交易人都回 `data_unavailable` | Paper 主機 `run-tool market data status`（14:48 台北） |
| 研究機 `i-00a653885562dc4aa` 已 prepare（映像 `742d9b7d`），可用空間約 22 GB，閒置計時器正常 | 研究機 `status` |
| 研究機整條路（export → sync → run-tool → upload → import）10/30 已跑通一次 | `workspace/decisions/2026-10-30-research-host.md` |
| TMF 自 2024-07-29 上市，TMF 轉移研究一律用 TX 訊號、TMF 成交，評估窗口 2024-07-30 起 | 0916 研究週期 configs |
| Shioaji `futures-kbars` 每次最多 30 個日曆日，只給研究用 | `tools/market/CLI.md` |
| 2025-08-20～2026-08-19 是多數舊假說封存的 final holdout，開啟一次需 Owner 明確批准 | `rules/research-sample-recency.md` |

`UNKNOWN`：Owner 本機（10/22～10/27 跑本機 Paper 時）是否仍保有完整的研究資料 `workspace/data/market`（含 TXFR1 分鐘棒與各 FinMind 廣度資料）；Shioaji 可回補多久的歷史分鐘棒；`tmf-bear-opening-vwap` 在 2026-09-23 決定裡「已被研究結論淘汰」的原始結論檔（Repo 內查不到，0916 週期只有凍結 config、沒有結果檔）。

## 3. 候選盤點（看結果前固定）

只列有已登錄 Engine、不需新寫回測程式的方向；每個都是 `regime_specialist`，執行契約沿用 Paper 現行日盤契約（08:47 進場、380 點保護停損、13:43 歸零、1 口、每邊 6／8 點成本）。

| # | 方向 | 候選 | 既有證據 | 需要的資料 | 判定 |
| --- | --- | --- | --- | --- | --- |
| B1 | Bull | `tmf-prior-day-volume-confirmed-return-long-only@0.1.0`（前一日放量上漲、Bull 時隔日做多；Engine `tx-prior-day-session-feature-intraday`，可 `run`） | TX 多方線索成本後為正；TMF 轉移在 2024-07-29～2026-08-10 只有 2 筆（皆獲利，最大一筆占 75%），`needs_evidence` | TX 日線（有）、TMF 日線 2024-07-29～（**缺**） | **第一批次便宜檢查**：只多 2026-08-11～2026-10-28 約 2.5 個月，預期仍是 `weak_or_sparse`；跑它是為了用新資料確認規則太稀疏，不是期待變成候選 |
| S1 | Bear | Bear 早盤 VWAP acceptance 做空（TX 研究 97 筆、6 點成本後 +1069、8 點後 +681、兩段 OOS 皆正；TMF 版 `tmf-bear-opening-vwap-paper` Engine 已存在） | 0831 重審 `exploratory_promising_unqualified`；0923 決定寫「已淘汰」但找不到結論檔 | TXFR1 分鐘棒 2021～、TMF 分鐘棒 2024-07～（**缺**，Shioaji 每次 30 天） | **第一批次候選 2**（Bear 唯一有正向證據的線索）。先用 0916 已凍結的 TMF baseline／stress config 重跑，釐清「淘汰」是資料缺漏還是績效；分鐘棒拿不到就記 Tool Gap 停止 |
| S2 | Bear | 四碼弱勢收盤廣度、ATM 隱含波動、下檔偏斜、融資去槓桿等 Bear continuation（coverage-only Engine） | 全部 `coverage_insufficient`／`rejected_before_performance`，不是績效否定 | FinMind 四碼廣度、TXO 日線（**缺**） | 第二批次：多了 2025-08～2026-10 的資料後重算 Coverage；需先補資料，本批次不跑 |
| B2 | Bull | `tmf-bull-slow-dual-moving-average-regime-specialist@0.1.0`（多日慢趨勢） | TX 五個事前版本全部為正且拿掉最大贏家仍正（2019 年後貢獻大、2012–2018 為負）；TMF 只有 1 趟完整交易，`watch`／prospective_required | TX／TMF 日線 | **真正的 Bull 路徑，但不是研究題**：規則已凍結、證據已到頭，剩下的是 Development 重跑＋多日路線的 Runtime／Release（`rules/tmf-multi-day-paper-1.1.0.yaml` 標 operational release pending）。另案走 `paper-ops`／plan-change，本批次不跑 |
| — | Bull | 市值領導 Bull continuation、全市場成交額 Bull continuation、Bull 早盤 VWAP／逆勢失敗 | `rejected_at_baseline`／`rejected`／`weak_or_sparse` | — | 淘汰，不重跑相同規則 |
| — | Bear | Bear 星期五去風險、TXO OI 重心遷移 | `exploratory_negative` | — | 淘汰 |

結論先講：**用現有凍結規則與日線資料，Bull 日盤沒有真正的候選**；Bull 的出路是 B2 的多日路線（另案）或新的 Bull 日盤假說（需要新 Engine，先記 Tool Gap 再決定要不要寫程式）。本批次能真正回答的是 Bear 的 S1。

事前聲明：B1、S1 都是對既有家族的 TMF 轉移，`evaluation_use` 固定 `exploratory_only`（同家族歷史結果已看過，不得稱為獨立 OOS）；評估結束日固定 2026-10-28；最後未看樣本改為前瞻 Paper 觀察，不另留歷史封存。看結果後不得改門檻、方向、Regime 或窗口。

## 4. 設計（最小必要）

1. **資料補齊（Owner 在 Paper 主機執行，Agent 給精確指令）**：Paper 的 workspace 每天已由 Runtime 同步 TMF 日線（`/srv/aiql/paper/workspace/data/market/finmind/TaiwanFuturesDaily/TMF`，2024-07-29 起）；把這個目錄原樣複製到 Development 同一路徑（Development container 停止時，檔案擁有者改為 Runtime 的 uid 10001）。只讀 Paper 的檔案，不改 Paper（§6 D1）。`run-host-tool` 的 `market data sync` 只接受 Shioaji `futures-kbars`，不能用來補 FinMind 資料。分鐘棒依 D2 的選擇補。
2. **資料搬到研究機**：Agent 用現有 `research-export → sync-data` 流程，新批次 `rb-20261030-01`。
3. **凍結假說與 Config**：B1 沿用 `strategies/library` 的 0.1.0 規則，只寫新的 frozen config（評估 2024-07-30～2026-10-28，6／8 點兩筆）；S1 直接沿用 0916 的 `bear-vwap/baseline-0.1.0.yaml`、`stress-0.1.0.yaml`（評估 2024-07-30～2025-07-23，不改）。Config 先 commit 再跑，每個 Run 綁一個 commit。
4. **回測**：研究機 `run-tool`，每個候選只跑 baseline（6 點）與 stress（8 點）各一次，不搜參數。
5. **寫回**：`upload-runs → research-import`，試驗紀錄進 Development SQLite；結論與 Run 摘要寫進研究週期目錄，Run 明細不逐檔提交。
6. **結果分流**：依 `rules/research-sample-recency.md` 三分類；值得升級者由下一個批次在 Development 凍結重跑並走 `strategy admit-provisional`（本批次不做）。

## 5. 不納入

- 任何 Strategy 升級、准入、Paper 切換、Release（結果出來後另案）。
- 新寫回測 Engine 或 Go Runtime Signal（Bull 多日趨勢的 Runtime 支援另案）。
- 第二批次的 Coverage 重算（S2）；等資料補齊後另開批次。
- 參數搜尋、改執行時間、改停損。

## 6. 需要 Owner 決定

- **D1 補 TMF 日線**：Agent 的指令單碰不到主機檔案，要 Owner 在 Paper 主機把 Paper workspace 的 TMF 日線目錄複製到 Development（三行指令由 Agent 給，約 1 分鐘）。不補就只能跑 TX，無法得到 TMF 結論。建議：補。
- **D2 分鐘棒來源**（S1 需要）：(a) Owner 本機若還有完整研究資料，複製 `workspace/data/market/shioaji` 到 Paper 主機 Development（最快）；(b) 用 Shioaji 以 30 天一段回補（2021～2026 約 70 次，由 Owner 或排程執行，Shioaji 可回補多久 `UNKNOWN`）；(c) 本批次放棄 S1，Bear 等第二批次。建議 (a)，不行就 (c)。
- **D4 Bull 怎麼辦**：(a) 接受本批次 Bull 可能零候選，Bull 走 B2 多日路線另開工作串；(b) 要我提 1～2 個新的 Bull 日盤假說與所需 Engine 的估工（寫程式，另一個 plan-change）。建議 (a) 先做，(b) 看 S1 結果再決定。
- **D3 舊資料封存**：B1 把評估直接延到 2026-10-28，等於把 2025-08-20 之後的資料一次看完。這是 `exploratory_only` 的轉移研究，不是開 final holdout 取資格；之後的獨立證據全靠前瞻 Paper。不同意就把評估結束日固定在 2025-08-19。

## 7. 驗證

- 研究週期目錄內每個 Run 都有 run_id、Config 與假說 SHA、成本、完整往返數、各窗口與各 Regime 結果、移除最大贏家後損益、零隔夜部位檢查。
- 研究機 Run 回到 Development 後 `backtest trial-history --run <id>` 查得到。
- 每次對 Paper 主機下指令前後各看一次 `status`：timers、Gate、容器健康不變。

## 8. 估工

- Agent：凍結 Config 與假說、搬資料、跑 4 個 Run、寫結論，約半個工作天（不含等資料）。
- Owner：D1 一次主機指令約 5 分鐘；D2 (a) 一次檔案複製；(b) 多次。
- 研究機費用：按開機時數，預估單次批次 1～2 小時。

## 9. Rollback

研究只產生證據。刪除研究機批次與 S3 暫存物件即可；Development 試驗紀錄 append-only 保留；不動 Paper。
