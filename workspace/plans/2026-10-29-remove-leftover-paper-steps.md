# 方案：拿掉 07:45 檢討與選擇器時代留下的 Paper 步驟

狀態：**草案，等 Owner 核准（合併本 PR 即核准）**。本檔是 plan-change 方案，不授予任何 Paper／Live、Risk、Broker 或部署權限。

來源：Owner 在 2026-10-29 的工作串有三次表態。21:04 在卡片上選「整個拿掉(建議)」，題目是「07:45 的每日檢討要怎麼處理？」。同一時間回「刪」，同意一起清掉文件「Paper 交易日完整流程」列出的舊步驟。在那之前他說：「7:45檢討 好像也不必要 我們自己在跑一段時間後來檢討」、「8:15的盤前還有必要？」。

## 1. 目標與完成條件

一句話目標：Paper 一個交易日只剩下影響下單的步驟，也就是 08:15 算訊號、08:47 進場、盤中停損、13:43／13:44 平倉，最後對帳收尾；夜盤同樣。每個策略的成績只從帳本的真實進出讀。交易行為不變。

可觀察的完成條件：

1. 新版主機上 `systemctl list-timers` 只剩 `aiql-portfolio-paper-tick` 與 `aiql-watchdog`，沒有 `aiql-daily-review`。11:00 沒有任何服務啟動，08:15 之後也沒有 `aiql-agent-paper-regime-shadow`。
2. 同一組情境測試（`portfolio_validation_batch`、`portfolio_lifecycle`）在改動前後的進場、停損、平倉、對帳結果相同。
3. 每個策略每一筆已平倉的 1 口（策略、進出價、淨損益、原因），不論多久以前，都能從 SQLite 讀出，也能在 Dashboard 的策略頁看到。
4. Repo 裡沒有影子帳本、自動停用、11:00 盤中決策、`select-strategy` 的策略與 AI 模式，也沒有單日試跑的 Risk 例外。

## 2. 已知事實（2026-10-29 依 main `187c5a5` 追程式）

- **07:45** `aiql-daily-review.timer` 呼叫 `runPortfolioDailyReview`（`cmd/quant-cloud-runtime/portfolio_review.go`）。它做三件事：記一筆 `DailyResearchReview`；`recordStrategyShadowLedger` 用回測成交程式替每個策略算影子損益；`checkStrategySuspensions` 依 `rules/strategy-suspension-tmf-day-1.0.0.yaml` 自動停用策略。這三件事都不下單。停用狀態會被兩處讀取：`opsruntime/daily_selection.go:235` 與 `cmd/quant-cloud-runtime/daily_selection.go:334` 的合格性檢查，停用的策略就不進場。
- **真實逐策略紀錄已存在**：`multidaypaper.Ledger.ClosedLots` 每筆是一個策略的 1 口，記策略、版本、進出價、成本、淨損益、平倉原因，以及是否為虛擬（互抵）成交。狀態裡只留最近 128 筆，但每次帳本修訂都是 `runtime_events` 的一列（`opsruntime/portfolio_ledger.go`，只新增不改），所以舊筆數仍在 SQLite 裡。Dashboard 的策略與交易頁（PR #184）讀的是 `loadStrategies`／`loadTrades`；它們是否已經涵蓋全部 ClosedLots，實作第一步要先查（UNKNOWN）。
- **11:00** `PortfolioWork` 在 `intraday_decision` 窗口派出 `aiql-agent-paper-decision-intraday.service`。worker 會再抓一次資料、開一個不連網容器，但 `runDailySelectionWorker` 對 intraday 永遠只輸出 `hold`（或沒有部位時輸出 `cash`／`flatten`），而且沒有任何下單路徑讀它（`internal/paperday/daily_worker.go:64-71`）。
- **08:15 之後** premarket 成功後會另外啟動 `aiql-agent-paper-regime-shadow.service`（`internal/papercontrol/decision.go:304`），再記一次同一個固定規則的盤勢。盤前本身已經用 `ObserveRegimeShadow` 當權威算過一次（`daily_worker.go:99`）。
- **舊名字**：
  - 每日 Context 叫 `paper-daily-selection`，`maximum_total_contracts: 1` 在程式裡的意思是每策略 1 口，帳戶上限在 portfolio program。
  - 日計畫 3.0.0 寫 `selection_mode: daily_decision`，還有 `intraday_decision`。
  - 進場設定寫 `agent_decision_times: ["08:15","11:00"]`（`tools/ops/lib/daily_release.py`）。
- **`select-strategy`**：仍接受指定單一策略與 `ai` 模式（`paper-host.md`「交易日與策略」）。
- **試跑例外**：`internal/paperrisk/tmf_policy13.go` 仍有單日試跑的 6000 元 Risk 例外（issue #183）。
- **主機白名單**：`deploy/aws-host/template.yaml` 的 SSM Document 有 `review-enable`、`resume-strategy`。

## 3. 能力沿用盤點

| 能力 | 狀態 | 本方案 |
| --- | --- | --- |
| 帳本逐策略 ClosedLots | 已部署未觀察（10/30 第一次真跑） | 沿用，改成每個策略成績的唯一來源 |
| Dashboard 策略／交易頁 | 已部署未觀察 | 沿用；若沒讀 ClosedLots 的完整歷史就接上 |
| 盤前算訊號（固定規則盤勢＋各策略訊號） | 已實際觀察（10/29 暫停驗證切換時跑過，結果 cash） | 不動，只改名 |
| 影子帳本、自動停用、每日檢討 | 已部署未觀察 | 刪除 |
| 11:00 盤中 worker、盤勢影子服務 | 已部署未觀察 | 刪除 |

## 4. 設計

1. **刪 07:45**
   - 移除 `aiql-daily-review.{service,timer}`、`runPortfolioDailyReview`、`shadow_ledger.go`、`strategy_suspension.go`，以及 `opsruntime` 的 review、shadow、suspension 寫入與讀取。
   - 移除 `paperday/shadow_ledger.go`、`suspension_policy.go`、`rules/strategy-suspension-tmf-day-1.0.0.yaml`。
   - 移除兩處合格性檢查裡的停用判斷，以及 `review-enable`、`resume-strategy` 指令。
   - Dashboard 移除每日檢討面板（`internal/dashboard/daily_review.go`、`home-overview.tsx`）。
   - 舊資料表與事件留在主機 SQLite 不動，不做遷移，新版只是不再讀寫。
2. **逐策略成績只讀帳本**：確認 Dashboard 的策略與交易 API 是從帳本修訂歷史讀出全部 ClosedLots。缺的話補一個讀取（唯讀，不改帳本格式）。
3. **刪 11:00 與盤勢影子服務**
   - 日計畫改為 4.0.0：拿掉 `intraday_decision`，`selection_mode` 改為 `independent_strategies`。
   - 刪除 intraday worker 路徑、`aiql-agent-paper-decision-intraday.service`、`aiql-agent-paper-regime-shadow.service` 與它的派送。
   - `agent_decision_times` 改為 `signal_time: "08:15"`。
   - 08:15 的 `premarket_decision` 改名為 `signal`，Host 單元也照新名稱產生。
4. **`select-strategy`**：只留「指定日 cash」。
5. **Risk**：刪 `tmf_policy13.go` 的試跑例外與它的測試。
6. **每日 Context 的欄位名不改**：`paper-daily-selection` 和 `maximum_total_contracts` 是已啟用的版本化契約，主機上正在用。改名會讓下一次 `prepare-daily` 讀不了現有 Context，就得寫一次性的遷移或相容程式，風險大過收益。改成在 Context 驗證程式、`paper-host.md` 與 `CONTEXT.md` 寫清楚：這兩個欄位是每策略 1 口、4000 元，帳戶上限看 portfolio program。
7. **白名單**：`template.yaml` 移除 `review-enable`、`resume-strategy`；Owner 之後更新 `ai-quant-lab-paper-host` stack 時生效。在那之前，這兩個指令到主機只會回 `unsupported`。
8. **Decision**：新增 `workspace/decisions/2026-10-29-remove-daily-review-and-auto-suspension.md`，記錄 Owner 的選擇。它取代 #165 的自動停用。

不做：不改進場、停損、平倉、對帳、Risk 上限與 Broker 路徑；不改夜盤；不改帳本格式。

## 5. 驗證

- `go test ./internal/... ./cmd/...`、`python -B scripts/check-paper.py --json`、`python -B -m unittest discover -s tests/harness`、`go test ./tests/repositoryhygiene/...`、`node scripts/dashboard.mjs check`。
- 情境測試前後比對：進場、停損、平倉、對帳的結果完全相同（完成條件 2）。
- 加一個測試：主機單元只產生 tick 與 watchdog；11:00 不派送任何服務。
- `safety-reviewer`：這次碰到 Paper 控制、合格性檢查與 Risk。
- 主機：新映像與控制包，`prepare-daily` 後先做暫停驗證切換，再請 Owner 跑零委託預演 `rehearse`，然後正式切換。這些都在平日 14:30 以後或周末做，不影響當天交易。

## 6. 估工

| 項 | Agent | Owner |
| --- | --- | --- |
| 4.1–4.5 程式、測試、文件 | 約 1 天 | — |
| 4.2 若要補 ClosedLots 歷史讀取 | 0.5 天 | — |
| 安全審查與修正 | 0.5 天 | — |
| 發版 | 我用白名單跑 | 合併 PR、跑一次 `rehearse`；之後找時間更新 stack |

## 7. Rollback

- 每個 PR 都可以 revert。發版後可以用前一版映像與控制包 `migrate-daily` 回去，前一版會重新啟用 07:45 排程，但要另外跑 `review-enable`。
- 主機 SQLite 裡舊的 review、shadow、suspension 資料不會刪，回滾後照常可讀。
