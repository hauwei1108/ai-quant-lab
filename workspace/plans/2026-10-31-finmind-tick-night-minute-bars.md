# 方案：用 FinMind 逐筆資料建 TX／TMF 夜盤分鐘 K 棒

狀態：**待 Owner 核准**。本檔是 plan-change 方案，把 2026-10-30 已核准的日盤資料集（PR #210，`workspace/plans/2026-10-30-finmind-tick-minute-bars.md`）延伸到夜盤；PR #210 §5 把夜盤列為「不納入」，所以要重新核准。只新增研究用的唯讀資料與回測讀取選項，不授予任何 Strategy、Paper、Risk、Broker 或 Live 權限。

來源：2026-10-31 Owner 要研究毫秒級以外的所有頻率；資料盤點（`workspace/research/data-inventory-2026-10-31.md`）列出夜盤分鐘棒是唯一缺資料的一層。Owner 10:42 台北在決定卡選「做，先寫方案給你看」。

## 1. 目標與完成條件

一句話目標：Paper 主機 Development 有 TX（2021-01-04 起）與 TMF（2024-07-29 起）到 2026-10-30 的夜盤分鐘 K 棒，由 FinMind `TaiwanFuturesTick` 決定性算出，形狀與既有 Shioaji 夜盤 Snapshot 相同，回測引擎可明示來源讀取；Paper 與 Live 不受影響。

可觀察的完成條件：

1. `market data sync --source finmind --dataset futures-kbars-from-tick --product TX|TMF --session night --start … --end …` 在 Development 可執行，`market data status --product TX|TMF --dataset futures-kbars-from-tick --session night` 列出覆蓋區間與排除日。
2. **驗證**：每個寫入的夜盤，近月 840 根的開／高／低／收與 FinMind `TaiwanFuturesDaily` 同日同契約的夜盤列（`trading_session=after_market`）相同，量的加總等於日線夜盤量（容許的常數關係寫進 Manifest）。對不上的夜盤一律排除並列出；第一批（TMF 最近 14 天）有任一條對不上就停下回報，不以「大致相同」放行。
3. 研究機用 `backtest run --minute-source finmind-tick` 讀夜盤成功，Run JSON 標 `exploratory_only`。
4. 回補期間 Paper `status` 的交易 timers、Gate、容器健康不變。

## 2. 已知事實（以 Repo 查證）

| 事實 | 來源 |
| --- | --- |
| FinMind 逐筆一次請求回一個商品一個日期的全部逐筆，含夜盤、所有月份與價差契約 | PR #210 方案 §2、`tools/market/lib/sources.py` `fetch_finmind_futures_tick` |
| 日盤聚合 `aggregate_tick_day_session_bars` 只取 08:45～13:45 | `tools/market/bin/market.py` |
| Snapshot 寫入、`latest-index.json` 與回測載入器已支援夜盤：840 根、`date_kind=session_open_calendar_date`（夜盤日期＝15:00 開盤那天）、目錄 `…/night/<product>/`、`requested_physical_end=end+1` | `write_minute_kbars_snapshot`、`backtest.py` `load_minute_market`（Shioaji 夜盤路徑） |
| 回測目前對 `finmind-tick`＋`night` 直接拒絕（`minute_market_session_invalid`） | `backtest.py` `load_minute_market` |
| Development 的 FinMind 方案是 sponsor，每小時 6,000 次 | 2026-10-31 `market entitlement` |
| Shioaji 夜盤分鐘棒要正式行情登入，Agent 拿不到，所以不能像日盤一樣拿 Shioaji 逐根比對 | 記憶、PR #210 |

`UNKNOWN`（第一批實測定案，記進 Manifest 與 decision，屬實作細節不重新核准）：

- FinMind 逐筆 `start_date=D` 回的夜盤是 D 晚上開盤的那一盤，還是 D 早上 05:00 結束、前一晚開盤的那一盤。
- 夜盤每分鐘是否都有成交（特別是 TMF 與 2021 年 TX 的凌晨），以及因此被整夜排除的比例。
- FinMind 日線夜盤列的日期歸屬（開盤日或下一交易日）。

## 3. 設計（最小必要）

### 3.1 身分

- 同一資料集 `FuturesKbars1mFromTick`，加 `session=night`；存放 `workspace/data/market/finmind/FuturesKbars1mFromTick/night/<TX|TMF>/`，與 Shioaji 夜盤同樣的目錄與 index 規則。列欄位與日盤版相同，`session="night"`、`trading_date`＝夜盤開盤的日曆日。
- Manifest 的 `derivation` 另寫夜盤版：`session=15:00:00_to_05:00:00_next_day`、`date_kind=session_open_calendar_date`、`closing_match_rule=ticks_timestamped_05:00:00_join_the_05:00_bar`、`contract_rule`（§3.2）、`validation=finmind_futures_daily_after_market_row`。固定 `research_only=true`、`qualification_eligible=false`。

### 3.2 聚合規則（事前固定）

1. 夜盤 D 的逐筆＝時間在 [D 15:00:00, D+1 05:00:00] 的逐筆；依 §2 第一個 `UNKNOWN` 的結果，請求 D、D+1 其中一個或兩個日期後依時間過濾，不靠 FinMind 的日期欄位歸屬。
2. 分鐘標記＝逐筆時間向下取整再加一分鐘（15:00:xx → 15:01），05:00:00 歸入 05:00 那根；跨午夜照實際日期時間標記。OHLC、`volume ÷ 2`、`amount ÷ 2` 與日盤相同。
3. 近月＝夜盤開盤日 D 之後（不含 D）才到期的最小月份：到期日（第三個星期三）13:30 後到期月已不交易，當晚夜盤就是次月。次月＝其後一個月，只做 roll observation。
4. 近月必須恰好 840 根、時間集合等於 15:01…05:00，否則整夜排除，列入 `excluded_signal_dates`（`incomplete_session`／`no_ticks`），不補值、不內插。沒有夜盤的日子（連假前一晚等）記為 `no_session`，不算錯。
5. 每夜近月 OHLC 與量和日線夜盤列核對（§1 第 2 條），不一致整夜排除並記原因 `daily_mismatch`。
6. 批次與錯誤處理沿用日盤版：每批最多 92 個日曆日（逐個請求日期串流處理，只保留未完成夜盤的逐筆）、請求間隔 1 秒、429／逾時退避、批內任一請求失敗整批不寫。

**2026-10-31 11:27 Owner 決定**：TMF 2025-12～2026-10 排除 20 夜（約 9%，多數只缺 1～3 分鐘沒成交）撞到下面的停止線，Owner 在決定卡選「補值」：近月一夜缺 10 分鐘以內用前一根收盤補、量記 0、逐根標記並揭露補值數；第一根缺或缺超過 10 分鐘仍整夜排除。17:11 TX 2026-07～10 有 33/61 夜缺 11～90 分鐘（大台凌晨常無成交）再撞停止線，Owner 選「放寬到 60 分鐘」，兩個商品同用。

**停下來問的條件**：TX 或 TMF 被排除的夜數超過該商品可用夜數的 5%，就停止回補並回報分布，請 Owner 決定改用「沒成交的分鐘用前一根收盤補、量記 0」或接受排除；不自行改規則。

### 3.3 回測

- `load_minute_market` 拿掉 `finmind-tick` 只能日盤的限制，讀 `night/` 目錄；其他檢查（840 根、`date_kind`、`requested_physical_end`、`qualification_eligible=false`）沿用 Shioaji 夜盤路徑。
- 沒有自動 fallback，兩個來源不混用；Run 一律 `exploratory_only`。Risk CLI 不改，FinMind 夜盤棒不能當 Paper 候選證據。

### 3.4 在哪裡跑

- 程式改在 `tools/market`、`tools/backtest` 與文件，依 `.claude/rules/git-flow.md` 直接進 `main`（不碰 Paper、Risk、Broker、部署路徑）。
- Development 換映像：研究機 `build-paper <main sha>` → Paper `import-release` → `release-development`，Agent 可自己下（PR #219 白名單）。換映像前先在研究串確認它沒有在跑 `research-import`。
- 回補：Development `run-tool`，只在日盤之外（台北 08:00～14:30 以外）跑。順序：TMF 最近 14 天（驗證）→ TMF 2024-07-29 起 → TX 由新到舊到 2021-01-04。約 TX 150 批、TMF 60 批，每批估 1～2 分鐘（`UNKNOWN`，第一批實測更新），請求數約 4,000 次，分兩三個盤外時段完成，額度不是限制。

## 4. 不納入

- 秒級／逐筆原始資料保存（另議，等有具體秒級假說）。
- 其他商品、Shioaji 夜盤回補、Go Runtime 讀夜盤分鐘棒、任何 Paper／Live 訊號。
- 夜盤策略的研究本身（研究串做）。

## 5. 驗證

- 單元測試（`python -B -m unittest tools.market.tests.test_finmind_tick_kbars tools.backtest.tests.test_backtest_cli`）：合成逐筆跨午夜→840 根；05:00:00 歸入；到期日晚上近月是次月；缺一分鐘整夜排除；無夜盤記 `no_session`；與日線夜盤列不一致整夜排除；日盤行為不變；回測讀 `finmind-tick` 夜盤、不混用來源。
- 第一批驗證結果寫進 `workspace/research/cycles/research-20261030-bull-bear-day-candidates/data/finmind-tick-minute-bars-validation.yaml` 新的 `night:` 段；回補完成在 `workspace/decisions/2026-10-30-finmind-tick-minute-bars.md` 補記夜盤範圍與排除日。
- `go test ./tests/repositoryhygiene/...`、`python -B -m unittest discover -s tests/harness`。
- 不碰 Risk、Broker、Execution、Paper 控制程式，不跑 `safety-reviewer`。

## 6. 估工

程式與測試約 3 小時；建映像與換 Development 約 20 分鐘；回補依實測 3～6 小時的 SSM 作業（分時段）。合計半天到一天。

## 7. Rollback

只新增目錄與選項：刪 `finmind/FuturesKbars1mFromTick/night/` 與新程式分支即可，日盤資料集與回測預設不變。
