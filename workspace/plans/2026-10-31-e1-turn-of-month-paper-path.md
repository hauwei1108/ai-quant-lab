# 方案：E1 月初效應做多進暫定 Paper（multi-day lane 第一個策略）

狀態：**草案，等 Owner 核准（合併本 PR＝核准方案；不等於 Paper 准入）**。本檔是 plan-change 方案，不是 Decision，不授予 Paper／Live、Risk、Broker 或部署權限。§6 第 2 點（總計畫虧損上限）另需 Owner 的版本化 Decision 與 `rules/` PR。

來源：2026-10-31 11:04 Owner 看完批次 4 結果後說「E1 看起來可以進 paper 了啊」；E1 已登記 issue #145 備選（11:05）。研究結論：`workspace/research/cycles/research-20261031-batch-4/conclusion-e1.yaml`（main fe04265）。

## 1. 目標與完成條件

一句話目標：讓 E1（月末最後一個交易日日盤開盤做多 TMF 1 口、持有到次月第 3 個交易日日盤收盤、380 點保護停損、不跨結算）成為 Paper 名單上第一個 multi-day lane 策略，與現有 4 個日盤策略同帳戶淨部位並行，不新增任何下單路徑、不越過 Owner 定的口數與計畫虧損上限。

可觀察的完成條件（對照原目標，不事後改寫）：

| # | 完成條件 |
| --- | --- |
| C1 | Development 對同一凍結假說重跑 baseline／stress 各一次，Run 進試驗紀錄庫，`backtest bias-check` 對 baseline Run 結論 `passed` |
| C2 | `strategies/library/tmf-turn-of-month-long/0.1.0.yaml` 登錄，`ops provisional-paper assess` 結論 `eligible_for_provisional_paper_observation`，`strategy admit-provisional` 進 `provisional_paper` |
| C3 | 主機 Paper Release 含 E1 的 multi-day Runtime Context；`rehearse` 在 multi-day lane 走到 Broker 授權邊界而不下單 |
| C4 | 第一個月末事件日：Paper 以 1 口做多進場、跨夜持有、在次月第 3 個交易日依規則歸零或中途停損，整筆有 Risk 決策、成交、對帳與 trace；Dashboard 看得到 |

C4 要等真實月末（最近一次 2026-11-28 日盤，視主機 Release 時間）。C1～C3 是本方案可直接做完的部分。

## 2. 已知事實與能力沿用盤點

| 能力 | 狀態 | 證據 |
| --- | --- | --- |
| multi-day lane（1 口、最長 20 個交易日、週末與換月事前宣告、60 秒 Risk 輪詢、跨夜停損） | **已部署未觀察** | `internal/multidaypaper`（book、advanced、monitor）、`internal/agentpaperexecution/portfolio_runtime.go`、`cmd/quant-cloud-runtime/portfolio_active.go:229`（`executePortfolioOpen` 對非日盤 lane 走 `runtime.Open`）；`rules/tmf-multi-day-paper-1.1.0.yaml` 狀態 `implementation_complete_operational_release_pending`；自 Portfolio Runtime 上線以來沒有任何策略放進這條 lane |
| multi-day Runtime Context 與 Signal 契約 | **已實作未接線** | `PortfolioRuntimeContext`（lane、execution_session、maximum_holding_trading_days、weekend_holding＋stress、roll、regime_policy）與 `PortfolioSignal`（strategy、trading_date、contract_id、side、regime、confidence）；`openPortfolioWithBroker` 讀 `--signal` 檔；目前沒有任何排程或產生器寫這個檔 |
| 持有時鐘退出 | 已實作未觀察 | `EndSession` 在日盤收盤後 `completed_trading_date` 讓時鐘 +1；`EvaluateRiskPoll` 在 `HoldingTradingDays >= MaximumHoldingDays` 時退出（`monitor.go:89`）。**待查證**：時鐘到期的實際平倉時刻是第 4 個交易日 13:45 收盤前還是之後第一次輪詢（夜盤 15:00 開盤）；兩者對應的假說退出價不同（§4 步驟 0） |
| Regime 欄位 | 已實作 | `OpenRequest` 要求 `EntryRegime` 非空、`regime_confidence_threshold` 0.60～0.85、`regime_policy` 二選一。E1 不綁 Regime → 用 `ignore_after_entry`，Signal 只「記錄」當日 TX Regime 證據，不做門 |
| 暫定准入鏈 | **已實際觀察**（類股 0.1.2，2026-10-28） | `hypothesis → Development 重跑 → development-evidence → strategy-candidate 登錄 → provisional-candidate → ops provisional-paper assess → strategy admit-provisional`；見 `workspace/research/cycles/research-20261027-sector-relative-0.1.2/` |
| 日線 Engine 的正式證據環境 | 已實際觀察 | 現有 4 個名單策略的 `market_roots` 都是 FinMind `TaiwanFuturesDaily`；E1 Engine `tx-daily-event-multiday` 也只讀日線。**不需要 Shioaji 分鐘棒重跑**（S1 需要是因為它是分鐘策略）；之前在串裡說要 Shioaji 重跑是錯的 |
| bias-check 對新 Engine | **待查證** | `backtest bias-check` 以 period_log 的 `position`／`held_contract`／`contract` 逐日比對；E1 Engine 的 period_log 有 `position`、`held_contract`，`contract` 欄位名要對齊，未跑過 |
| 月末訊號產生器 | **尚未實作** | 需要一個確定性的程式（Go，`quant-cloud-runtime`）依已驗證交易日曆判定「今天是本月最後一個交易日且距最後交易日 ≥3 日」，寫出 `PortfolioSignal`（side=buy、contract=R1 當月）；沒有 AI、沒有網路、沒有金鑰 |
| 排程 | 尚未實作 | 現有 `paper-day-plan-4.0.0` 只排日盤 lane 的 08:15 signal／08:46 open／13:43 close。multi-day 需要：月末日 08:45 寫訊號＋`paper-portfolio open --signal`；持有期間的 60 秒輪詢與夜盤監控是否已由現有 portfolio tick 覆蓋，步驟 0 查證 |
| 總計畫虧損上限 | **衝突，需 Owner 決定** | `rules/tmf-multi-day-paper-1.1.0.yaml`：`min(淨值×5%, 16,000)`，Paper 模型資金 320,000 → 16,000。現在 4 個日盤策略各 3,960 = 15,840；加 E1 3,800 = 19,640 > 16,000 → `aggregate_planned_loss_over_limit`。月末日若 4 個日盤策略都有訊號，E1 或日盤 lot 會被 Risk 拒絕；E1 持有的 4 天內，日盤 4 口也放不滿。見 §6 |

## 3. 不納入

- 不改 E1 的機制、持有天數、停損或方向（研究凍結；Paper 版本 0.1.0 只把假說翻成執行契約）。
- 不做 cross-horizon hedge（日盤相反訊號抵銷多日部位後的恢復規則）：E1 進場日同時有日盤做空訊號時，帳戶淨部位自然抵銷、各自記帳，不另寫恢復邏輯；這是 `rules/tmf-multi-day-paper-1.1.0.yaml` 已允許的行為。
- 不做換月：E1 距最後交易日 <3 日不進場、持有 ≤4 個交易日，永不跨結算；Context `roll_allowed: false`。
- 不碰 Live、不改 Broker Tool、不改 Risk 政策數字（§6 第 2 點若 Owner 核准，由 Owner Decision 與另一個 `rules/` PR 處理）。
- 不把 S1 一起處理。

## 4. 步驟（最小必要）

**步驟 0　可行性查證（半天，不改程式）**
1. 讀 `multidaypaper` 測試與 `portfolio_active.go`，確認時鐘到期的平倉時刻；若是夜盤開盤而非日盤收盤，E1 的 Paper 執行契約就寫「次月第 3 個交易日日盤收盤後、夜盤開盤時歸零」，並在 Development 用同一 Engine 加一個 `exit: next_session_open` 選項重跑一次作為正式證據（這是對應 Runtime 的執行契約，不是調參；研究版 0.1.0 結論不動）。若 Runtime 能在 13:45 收盤前平倉，就不需要。
2. 跑一次 `backtest bias-check` 對 TX baseline Run `bt-99d4f94dc2723e41be49`（本機或研究機），確認 Engine 的 period_log 欄位能被比對。
3. 確認現有 portfolio tick 是否已涵蓋 multi-day 持有期間的輪詢與夜盤監控（`paper-day-plan-4.0.0`、`deploy/` 的 systemd 單元）。
結果回報 Owner 一次，再進步驟 1。

**步驟 1　Development 正式證據（半天）**
- 假說 `tmf-turn-of-month-long-0.1.0.yaml` 已凍結（sha 2f379c6e…）；Config 用 `e1-tmf-transfer-baseline／stress`（評估 2024-07-30～2026-10-28）。因為 Development 映像要含 Engine（main ≥ d19b01a），先 `build-paper` ＋ `release-development`（與資料串協調 run-tool）。
- 在 Development `backtest run` baseline／stress，`backtest bias-check --run <baseline>`，`backtest retail-gates`。
- 寫 `development-evidence.yaml`（照 0.1.2 格式），含 Run ID、SHA、資料快照清單、映像 digest。

**步驟 2　Strategy Version 與准入（半天，走 PR：`strategies/**`）**
- `strategies/library/tmf-turn-of-month-long/0.1.0.yaml`：候選定義（規則：訊號＝交易日曆；進場＝月末最後一個交易日日盤 open 後 1 口；退出＝次月第 3 個交易日依步驟 0 結論；停損 380 點；持有 ≤4 個交易日；不跨結算；weekend_holding=true）。
- `paper-contract-0.1.0.yaml`（執行契約，frozen）、`provisional-candidate-0.1.0.yaml`。
- 週末與跨夜壓力數字從 Run 的 round_trip_log 算：TMF 27 筆最大單筆虧損 −1,713 點（2025-04-07 關稅跳空，17,130 元），TX 95 筆最大 −1,086 點；`overnight_stress_twd` 與 `weekend_stress_loss_twd` 取 TMF 歷史最差一筆（17,130）並揭露：這個數字 > 單一策略計畫虧損 3,800，也 > 現行總上限 16,000，是 §6 第 2 點必須先決定的原因。
- `ops provisional-paper assess` → `workspace/validation/provisional-paper/…`；`strategy admit-provisional`。

**步驟 3　Runtime：訊號產生器、Context、排程（1～1.5 天，走 PR：`cmd/**`、`internal/**`、`workspace/context/**`、`deploy/**`；跑 `safety-reviewer`）**
- `quant-cloud-runtime paper-portfolio turn-of-month-signal`：讀已驗證交易日曆與 Shioaji R1 合約月份，只在「今天是本月最後一個交易日且距最後交易日 ≥3 日」寫 `PortfolioSignal`，否則寫 `cash` 證據；當日 TX Regime 證據只記錄。Golden test：2026-11-28（週五）、月末遇休市順延、距結算 <3 日不進場、1 月農曆年。
- multi-day Runtime Context `workspace/context/tmf-turn-of-month-long-multi-day-paper-1.0.0.json`：`lane: multi_day`、`execution_session: day`、`maximum_holding_trading_days: 4`、`planned_loss_twd: 3800`、`stop_distance_points: 380`、`regime_policy: ignore_after_entry`、`regime_confidence_threshold: 0.60`、`weekend_holding: true` ＋ stress 證據 ID、`roll_allowed: false`。
- 排程：月末日 08:45 `turn-of-month-signal` → `paper-portfolio open --signal`（沿用現有 timer 樣式）；持有期間用既有輪詢；日盤 `EndSession` 讓時鐘走動。
- `rehearse` 擴到 multi-day lane。
- Release：`build-paper` → `import-release` → `migrate-daily`（Paper 暫停與恢復列為同一任務的完成條件）。

**步驟 4　觀察**：第一個月末事件完整走完（C4），寫 Paper 觀察紀錄；之後再談是否有第二個 multi-day 策略。

## 5. 驗證

- 步驟 1：Development Run 的 retail-gates 與 bias-check 結果照實寫，`not_observed` 的層就寫 `not_observed`。
- 步驟 2：`strategy show`、`ops provisional-paper assess` 的 JSON；hygiene 測試。
- 步驟 3：`go test ./internal/multidaypaper/... ./internal/agentpaperexecution/... ./cmd/quant-cloud-runtime/...`；訊號產生器 golden test；`safety-reviewer`；主機 `rehearse`；`status` 顯示 multi-day lane 空倉與 Context 綁定。
- 不擴到無關策略、Session 或歷史 Evidence。

## 6. 需要 Owner 決定

1. **核准本方案**（合併本 PR）。
2. **總計畫虧損上限**（Risk 硬上限，只能由版本化 Decision 授予；`rules/tmf-multi-day-paper` 改版走 PR）。三個選項：
   - A（建議）：上限改 `min(淨值×5%, 20,000)`，Paper 模型資金 320,000 → 400,000；5 口（4 日盤＋1 多日）各 4,000 剛好放滿。週末壓力 17,130 仍超過 20,000 的單策略份額，需在 Context 把 `weekend_stress_loss_twd` 定為 Owner 可接受的數字（規則要求 ≥ 計畫虧損 3,800），並揭露歷史最差一筆。
   - B：維持 16,000；E1 只在日盤 lot 有空位時進場，日盤策略有訊號時優先。E1 很可能常被擋，觀察價值低。
   - C：維持 16,000，E1 計畫虧損縮到 160（不可能，380 點 × 10 = 3,800 是假說定的）。排除。
3. **月末日的進場順序**：E1 08:45 與日盤 08:46 幾乎同時；建議 E1 先（08:45），因為它一個月只來一次。
4. 步驟 0 若發現時鐘退出是夜盤開盤，是否接受「退出改在夜盤開盤」（我建議接受並以 Development 重跑作正式證據，不改 Runtime）。

## 7. 估工

| 步驟 | Agent | 主機／等待 |
| --- | --- | --- |
| 0 查證 | 0.5 天 | — |
| 1 Development 證據 | 0.5 天 | release-development 約 15 分鐘，與資料串協調 |
| 2 Strategy Version＋准入 | 0.5 天 | PR 合併 |
| 3 Runtime＋Release | 1～1.5 天 | PR 合併、Release 約 30 分鐘（盤外） |
| 4 觀察 | — | 第一個月末事件（最近 2026-11-28） |

合計 Agent 約 2.5～3 天，兩個 PR（strategies／validation；cmd／internal／context／deploy），加 Owner 的 Decision。

## 8. Rollback

- 步驟 1～2 只產生不可變證據與登錄，不影響 Paper。
- 步驟 3 的 Release 出問題：`migrate-daily` 回前一版；E1 Context 不在 Release 內就等於不存在；multi-day lane 若已持倉，`safe-close` 歸零兩條 lane。
- 第一個事件結果不好不是回滾理由；依 `provisional-paper-admission` 的 FIFO 與 revalidation 規則處理。
