# 方案：用 FinMind 逐筆資料建 TX／TMF 日盤分鐘 K 棒資料集

狀態：**已核准**（2026-10-30 合併 PR #210；決定記錄 `workspace/decisions/2026-10-30-finmind-tick-minute-bars.md`）。本檔是 plan-change 方案，只新增一個研究用的唯讀資料能力與回測的資料來源選項；不授予任何 Strategy 升級、Paper、Risk、Broker 或 Live 權限，也不改研究證據的資格規則。

來源：2026-10-30 Owner 在工作串「研究可用策略」問「Bear 候選要的分鐘 K 棒資料從哪裡來? finmind拿不到?」並確認「本機沒有」。研究批次 1（`workspace/plans/2026-10-30-bull-bear-day-strategy-research.md` §6 D2）的 Bear 候選 S1 需要 TXFR1 分鐘棒 2021 年起、TMF 分鐘棒 2024-07 起；舊 AWS Development 的分鐘棒已隨舊 stack 刪除，Owner 本機也沒有，Shioaji 每次只能回補 30 個日曆日且可回補多久 `UNKNOWN`。

## 1. 目標與完成條件

一句話目標：Paper 主機 Development 的 `workspace/data/market` 裡有 TX（2021-01-04 起）與 TMF（2024-07-29 起）到 2026-10-28 的日盤分鐘 K 棒，由 FinMind `TaiwanFuturesTick` 逐筆資料決定性地算出，形狀與既有 Shioaji `FuturesKbars1m` Snapshot 相同（近月連續契約、每個可用日恰好 300 根 08:46–13:45 分鐘棒、immutable JSONL＋Manifest＋selector index），回測引擎可以在明示來源的情況下讀它；Paper 與 Live 不受影響。

可觀察的完成條件：

1. `market data sync --source finmind --dataset futures-kbars-from-tick --product TX|TMF --start … --end …` 在 Development container 可執行；每次成功同步新增一組不可變 Snapshot，`market data status` 列出覆蓋區間。
2. 與 Shioaji 重疊的近 30 個日曆日（兩個商品各一次 `run-host-tool` 的 `futures-kbars`）逐根比對：同一交易日、同一分鐘標記的 Open／High／Low／Close 完全相同，Volume 的對應關係是一個常數並寫進 Manifest；任一條不成立就停下回報，不以「大致相同」放行。
3. 研究機上用 0916 已凍結的 `bear-vwap/baseline-0.1.0.yaml` 跑一次 `backtest run`（宣告分鐘來源為 FinMind 衍生），Run JSON 的 evidence 列出衍生資料的 Manifest 與 SHA-256，而且 `evaluation_use` 維持 `exploratory_only`。
4. 回補期間與結束後 Paper `status` 的交易 timers、Gate、容器健康不變。

## 2. 已知事實（2026-10-30 以 Repo 與 Git 查證）

| 事實 | 來源 |
| --- | --- |
| Repo 已有 FinMind `TaiwanFuturesTick` 讀取：一次請求回一個 `futures_id` 一個交易日的全部逐筆（含夜盤、所有月份與價差契約），欄位 `date, futures_id, contract_date, price, volume`；2025-08-19 早盤 30 分鐘 TX 有 8,773 筆 | `tools/market/lib/sources.py` `fetch_finmind_futures_tick`、`research-20260826-…/probe.yaml` |
| 既有用法只做摘要（`TX-TICK-TIME-BURST`，每批最多 63 個日曆日，2021-04-01～2025-08-19 已跑過）與單日探針；沒有保存逐筆、沒有建分鐘棒 | `tools/market/bin/market.py` `data sync` 的兩個 tick 分支 |
| FinMind 清單把 `TaiwanFuturesTick` 列為「API／儲存成本很高，等有具體假說再用」；文件歷史 2011-01-03 起 | `research-20260826-finmind-sponsor-data-inventory/inventory.yaml` |
| Owner 是 FinMind sponsor（每小時 6,000 次）；逐筆請求是每商品每交易日一次，TX 約 1,420 日＋TMF 約 550 日 ≈ 2,000 次，額度不是瓶頸，單次回應大小與下載時間才是（`UNKNOWN`，第一批實測） | `tools/REGISTRY.yaml` `finmind_entitlement`；記憶 10/28 |
| Shioaji `FuturesKbars1m` 的形狀：列欄位 `source, dataset, product, contract(TXFR1/TXFR2), continuous_contract, research_role, signal_eligible, trading_date, session, timestamp, open, high, low, close, volume, amount, source_timestamp_raw, timestamp_normalization`；R1 每日恰好 300 根 08:46–13:45（分鐘「結束」標記），不完整日逐日排除、不補值；Manifest 有 `contract_coverage`、`excluded_signal_dates` 與安全欄位；`latest-index.json` 只是選取器 | `market.py` 5422–5760、`aggregate_historical_session_kbars`、`tools/market/CLI.md` |
| 回測讀分鐘棒的唯一入口 `load_shioaji_minute_market` 寫死 `source=shioaji`、`dataset=FuturesKbars1m`、根目錄 `shioaji/FuturesKbars1m`、訊號契約 `TXFR1`／`TMFR1`；5 個呼叫點（含 TMF 轉移引擎讀 TMF 成交＋TX 訊號） | `tools/backtest/bin/backtest.py` 12135 起 |
| Risk CLI 的 Paper 候選評估只認 `shioaji_futures_kbars_1m_manifest` 類型的 evidence | `tools/risk/bin/risk.py` 1850 起 |
| Development container 掛有 `FINMIND_TOKEN`、有網路、記憶體上限 1200m；`run-tool` 單次上限 30 分鐘、stdout 1 MB；Paper 主機是 t4g.small（2 GiB），Paper container 768m | `internal/papercontrol/container.go`、`host_actions.go` |
| `run-host-tool` 只接受 Shioaji `futures-kbars`（TX／TMF，日盤 ≤30 日），不能用來跑 FinMind 同步；但正好可以拿來做第 2 條的重疊比對 | `deploy/host/historical_market.py` |
| `research-export` 打包整個 Development `workspace/data/market`，新資料集不需改搬運程式 | `workspace/decisions/2026-10-30-research-host.md` |
| Development 要用新版 CLI 必須換映像：Agent 可在研究機建映像並 `import-release`，但 `release-development <image>` 不在 Agent 白名單，要 Owner 在主機執行一次 | `docs/operations/paper-host.md`「其他發布」；記憶 10/29 |

`UNKNOWN`：FinMind 對 `data_id=TMF` 的逐筆是否存在、從哪天開始；FinMind 逐筆 `volume` 是單邊還是雙邊（舊探針標 `double_sided`，待第 2 條比對定案）；Shioaji R1 在到期日當天指的是到期月還是次月；Shioaji 13:45 那根是否包含 13:45:00 的收盤撮合；單日 TX 逐筆回應的大小與下載時間。

## 3. 能力沿用盤點

| 能力 | 狀態 | 本方案 |
| --- | --- | --- |
| FinMind 逐筆讀取 `fetch_finmind_futures_tick` | 已實際觀察（2021-04～2025-08 跑過摘要） | 沿用；加 429／逾時的退避與重試 |
| 逐筆→分鐘棒聚合 | 尚未實作 | 新增（§4.2） |
| 近月／次月契約選擇 | 已實作 `select_expiry_safe_tick_contract`（>3 交易日的到期安全規則，是研究摘要用的，不等於 R1） | 不沿用其規則；新寫「依 `contract_date` 選最近未到期月份」以對齊 Shioaji R1（§4.2） |
| 不可變 Snapshot＋Manifest＋index 的寫入 | 已實際觀察（Shioaji 分支） | 抽成共用函式，兩個來源共用 |
| 回測分鐘棒載入 `load_shioaji_minute_market` | 已實際觀察 | 改成可宣告來源的 `load_minute_market`，預設行為不變（§4.3） |
| 在 Development 執行 Market CLI（`run-tool`） | 已實際觀察 | 沿用 |
| Shioaji `futures-kbars` 經 `run-host-tool` | 已實際觀察 | 沿用，只做重疊比對 |

## 4. 設計（最小必要）

### 4.1 新資料集的身分

- 來源 `finmind`、資料集 `FuturesKbars1mFromTick`、商品 `TX`／`TMF`、只有 `day` session。存放 `workspace/data/market/finmind/FuturesKbars1mFromTick/<TX|TMF>/`，檔名、Manifest、`latest-index.json` 的規則與 Shioaji 分支相同。
- 列欄位與 Shioaji 相同，`source=finmind`、`dataset=FuturesKbars1mFromTick`、`contract` 仍用 `TXFR1`／`TXFR2`（`TMFR1`／`TMFR2`）當「近月／次月連續契約」的角色標籤（回測引擎用它過濾），另加 `contract_date`（實際月份 YYYYMM）與 `tick_count`。不冒充 Shioaji：來源欄位、目錄、Manifest 都寫 FinMind。
- Manifest 加 `derivation`：`contract_rule`、`bar_label=minute_end`、`volume_basis`（第 2 條比對定案的常數）、`amount_basis=sum_price_times_volume`、`closing_match_rule`，以及每日 `tick_count`。固定 `research_only=true`、`qualification_eligible=false`、`immutable/read_only=true`、`account_queries=false`、`order_effect/paper_effect/live_effect=none`。

### 4.2 聚合規則（事前固定，看到比對結果前不改）

1. 每個交易日對 FinMind 發一次請求；只取 `date` 的日期等於該交易日、`contract_date` 為六碼月份（排除價差契約）、08:45:00 ≤ 時間 ≤ 13:45:00 的逐筆；夜盤逐筆不用。
2. 近月＝當日有成交、到期日（該月第三個星期三）不早於交易日的最小 `contract_date`；次月＝其後一個。到期日當天近月仍是到期月（與 Shioaji R1 的對應由第 2 條比對確認；不一致時以比對結果改規則並記在 Manifest，這是實作細節，不重新核准）。**比對結果（2026-10-30）**：到期日 2026-10-21 到期月只交易到 13:30（285 根）；Shioaji R1 當天 08:46–13:30 是到期月、13:31–13:45 是次月（R2 同樣在 13:31 從次月換到再下一月），所以規則改為到期日當天在 13:31 那根盤中換月，與 Shioaji 逐根相同。
3. 分鐘標記＝逐筆時間向下取整到分鐘再加一分鐘（08:45:xx → 08:46），13:45:00 的收盤撮合歸入 13:45 那根；每根 `open/high/low/close` 取該分鐘首筆、最高、最低、末筆價，`volume` 為逐筆量加總再乘以比對定案的常數，`amount` 為 Σ價×量。**比對結果（2026-10-30）**：常數是 1/2（FinMind 逐筆量是買賣雙邊），`amount` 同樣除以 2。
4. 近月必須恰好 300 根且時間集合等於 08:46…13:45，否則該日整日排除並列入 `excluded_signal_dates`（原因 `incomplete_day`／`no_ticks`）；不補值、不內插。次月只做 roll observation，稀疏不阻塞近月。
5. 不保存逐筆原始資料（單日數十 MB，`inventory.yaml` 已說明儲存成本），只保存分鐘棒；每日 `tick_count` 與 Manifest SHA-256 是重算的對照依據。
6. 批次：每次 `--start/--end` 最多 14 個日曆日（約 10 個交易日），逐日請求、逐日釋放記憶體；請求之間停 1 秒，HTTP 429／逾時退避 60 秒最多 3 次；批次內任一日失敗就整批不寫（維持「成功才新增不可變 Snapshot」）。`--dry-run` 只回報將請求的日期。

### 4.3 回測怎麼讀

- `load_shioaji_minute_market` 改名 `load_minute_market(product, start, end, *, source, …)`，`source` 為 `shioaji`（目前根目錄與契約，行為不變）或 `finmind-tick`（新根目錄，Manifest 另需 `derivation` 與 `qualification_eligible=false`）。
- `backtest run` 新增 `--minute-source shioaji|finmind-tick`，預設 `shioaji`；選 `finmind-tick` 時 Run JSON 的 `data` 與 `evidence` 寫明 `minute_market_source=finmind-tick`，並強制 `evaluation_use=exploratory_only`。5 個呼叫點都改走同一個參數；不做自動 fallback（兩個來源不混用、不互補）。
- Risk CLI 不改：它只認 Shioaji Manifest，所以 FinMind 衍生棒**不能**作為 Paper 候選評估的分鐘證據（§6 D1）。

### 4.4 在哪裡跑、怎麼跑

- 回補在 Paper 主機 Development container 用 `run-tool` 執行（有 token、有網路；不碰 Paper、Live、Host Broker、秘密檔）。Agent 依序下約 200 次 `run-tool`（TX 約 140 批、TMF 約 55 批），每批前後核對回傳的 `data_start/data_end/excluded_signal_dates`。
- 只在日盤之外跑（台北 14:30 之後或 08:00 之前）：Paper 768m＋Development 1200m 接近主機 2 GiB，不讓回補與 Paper 日盤爭資源。回補是已授權的長任務，一批完成不是終點，做到 2026-10-28 為止。
- 順序：先 TMF（確認 FinMind 有 TMF 逐筆、資料量小）、再 TX 由新到舊。
- 資料進研究機沿用 `research-export → sync-data`。

### 4.5 文件與登錄

- `tools/market/CLI.md`、`tools/backtest/CLI.md`、`tools/REGISTRY.yaml` 加新資料集與 `--minute-source`；`market data status` 列出新資料集覆蓋。
- 合併後在 `workspace/decisions/2026-10-30-finmind-tick-minute-bars.md` 記錄：決定來源（本 PR 合併）、精確範圍、§6 的結論、明確不包含的項目。

## 5. 不納入

- 夜盤分鐘棒、其他商品、保存逐筆原始資料、Parquet 全市場路線（SponsorPro）。
- Go Runtime 讀分鐘棒、任何 Paper／Live 訊號、Risk CLI 接受 FinMind 衍生證據。
- Shioaji 分鐘棒的回補（若 Owner 之後決定要用 Shioaji 補近期，是另一件事）。
- 研究批次 1 本身的回測與結論（由「研究可用策略」工作串做）。

## 6. 需要 Owner 決定

- **D1 衍生棒的證據地位**：(a) 只做探索證據（研究機與 Development 的 `exploratory_only` 回測都可用；要進暫定准入的凍結重跑，分鐘資料仍須 Shioaji 來源或另一次 Owner 決定）；(b) 等同 Shioaji（Risk CLI 也要改）。建議 (a)：第 2 條比對只能證明近 30 天一致，無法證明 2021 年起每一天都一致，且 FinMind 不是我們的成交來源。合併本 PR 視為選 (a)。
- **D2 一次主機操作**：新 CLI 要進 Development 得換映像；Agent 在研究機建好並 `import-release` 後，請 Owner 在主機跑一次 `sudo aiql-agent-paper release-development <image>`（Agent 會把精確指令與 image 給出）。不做就只能等下一次 Paper 成對升級順帶更新 Development（是否順帶更新 `UNKNOWN`）。

## 7. 驗證

- 單元測試（`python -B -m unittest tools.market.tests.test_market_cli`、`tools.backtest.tests.test_backtest_cli`）：合成逐筆→300 根；缺一分鐘整日排除；到期日契約選擇；價差契約排除；13:45:00 歸入；重疊日期不覆寫舊 Snapshot；429 退避與整批不寫；`--minute-source` 預設不變、`finmind-tick` 讀新目錄並拒絕缺 `derivation` 的 Manifest；不混用兩個來源。
- 完成條件第 2 條的重疊比對結果（逐根相同的日數、Volume 常數、不一致清單）寫進研究週期目錄 `workspace/research/cycles/research-20261030-bull-bear-day-candidates/data/finmind-tick-minute-bars-validation.yaml`。
- `go test ./tests/repositoryhygiene/...`、`python -B -m unittest discover -s tests/harness`。
- 不碰 Risk、Broker、Execution、Paper 控制程式，不另跑 `safety-reviewer`。

## 8. 估工

- Agent 開發：同步命令與聚合 4 小時、回測來源參數與測試 2 小時、文件與登錄 1 小時；重疊比對 1 小時。
- 等待：CI；Owner 一次 `release-development`（約 2 分鐘）；研究機建映像約 10 分鐘。
- 回補：每批約 3～5 分鐘（`UNKNOWN`，TMF 第一批實測後更新），約 200 批，分 3～4 個非日盤時段完成；FinMind 額度不是限制。

## 9. Rollback

只新增檔案與一個預設不變的選項。要撤回：刪 `finmind/FuturesKbars1mFromTick/` 目錄與新程式分支，回測預設行為從頭到尾未改；不動 Paper、Live、Risk、Broker。
