# 方案：每個策略獨立交易，拿掉盤前選擇器

狀態：**草案，等 Owner 核准（合併本 PR 即核准方案；口數上限另需 §5 的 Decision）**。本檔是 plan-change 方案，不授予任何 Paper／Live、Risk、Broker 或部署權限。

來源：2026-10-29 Owner 在工作串的三句話：「我用了 Freqtrade 以後發現一個 bot 執行一個策略更有效率」、「策略本身應該就能判斷當日要不交易，所以選擇器的作用好像是重工，而且增加程式的複雜性」、「硬上限是 1 口 這是可以解除的」、「不用理會目前在運行的服務 因為這套本來我就打算換掉」。這取代 `2026-10-28-paper-portfolio-program.md` 的 §4-D（原本 D 要等影子帳本 1–2 個月、且程式先休眠）：D 提前、而且是唯一模式；C 多空策略排在 D 之後。

## 1. 目標與完成條件

一句話目標：Paper 每天不再由 AI 挑一個策略，而是名單上每個合格策略各自決定「今天做多、做空或不做」，各自 1 口、各自停損、各自記帳；帳戶只持有它們的淨部位、只下差額；不新增任何下單路徑，口數上限由 Owner 的 Decision 定。

可觀察的完成條件：

1. 一個真實交易日：每個名單策略各有一筆當日紀錄（intent、虛擬成交、損益），帳戶實際部位等於各策略意圖的淨值，13:43 歸零、對帳通過。
2. Runtime 與主機上沒有 Codex／OpenAI 的呼叫路徑；`/etc/aiql/secrets/OPENAI_API_KEY` 可以刪除而不影響任何排程。
3. Risk 拒絕任何超過 Decision 口數上限或總計畫損失上限的委託（測試證明）。
4. 自動停用（B）對每個策略的獨立紀錄照常生效。

## 2. 已知事實（查 Git 與程式）

- 現行流程：08:15 `premarket` worker 組 `InputSnapshot`（名單候選、各自 eligible、市場證據），Codex 讀它產生 `DailyProposal`（挑一個策略或 cash，並給 Regime），Runtime 驗證後寫 `Decision`（1 口、`maximum_planned_loss_twd` 4000）；08:47 `open-daily` 把 Decision 轉成單一 `PortfolioSignal`（`internal/agentpaperexecution/portfolio_daily_signal.go`）→ `PortfolioRuntime.Open` → Risk → Broker；11:00 Codex 給 hold／flatten 建議；13:43 `close-day`、13:44 獨立安全、對帳。
- **Regime 的權威來源是 Codex**（`rules/market-regime/tmf-daily-2.1.0.yaml`：`evaluator: market_agent_with_deterministic_runtime_audit`），Runtime 的 `ObserveRegimeShadow` 只是非權威的固定規則稽核（SMA120、60 日報酬、波動百分位）。拿掉 Codex 就要把固定規則升為權威。
- 每個策略的 hypothesis 已經自帶完整判斷：訊號→方向（long／short／cash）、`regime_eligibility`、`protective_stop_points`、最多 1 口、開盤跳空過濾。策略「自己判斷今天要不要做」的能力已經存在，被選擇器包在外面。
- 部位簿 `internal/multidaypaper.Book` 只有兩個槽：`Day` 一個、`MultiDay` 一個；`paperrisk.EvaluateTMFPortfolio` 寫死帳戶總口數 ≤ 2、平倉數量 = 1；`rules/tmf-multi-day-paper-1.0.0.yaml` `maximum_day_contracts: 1`、`maximum_account_contracts: 2`；日計畫 `paper-day-plan-3.0.0.yaml` `maximum_total_contracts: 1`；Context `maximum_total_contracts: 1`、`maximum_planned_loss_twd: 4000`。
- 帳戶總計畫損失另有程式上限：`multidaypaper.AggregateLossLimitTWD` = 已驗證權益 ÷ 20，再截到絕對上限；這一層不因本方案放寬。
- A 影子帳本（PR #169）已經會對每個名單策略算「凍結訊號＋回測成交程式的虛擬成交與損益」，B 自動停用讀它。本方案的「每策略獨立紀錄」直接沿用這套計算，不另寫一套。
- `policylease.StrategyAllocation`（多策略權重）存在但沒人用；本方案不用權重（各 1 口），不沿用。
- 主機現況（2026-10-29 10:00）：成對升級在演練步驟失敗、原映像 `0baf3ea7` 已不在主機、復原程式只會退回原映像 → 卡在 pending＋Gate，Paper 暫停空手。Owner 決定不救。主機上沒有任何需要保留的部位或歷史（模擬帳戶、第一天就是 cash）。

## 3. 能力沿用盤點

| 能力 | 狀態 | 本方案 |
| --- | --- | --- |
| 策略訊號（`strategy evaluate --purpose paper`，9 個引擎共用規則核心） | 已實際觀察（影子帳本用它） | 沿用，對每個 eligible 策略呼叫 |
| 固定規則 Regime（`ObserveRegimeShadow`，spec 2.1.0） | 已部署未觀察（只當稽核） | 升為權威；spec 的 `evaluator` 改為 deterministic（新版本 2.2.0，綁 SHA） |
| 候選合格性（roster、`VerifyDailyStrategyEligibility`、自動停用） | 已實際觀察 | 沿用不改 |
| 影子成交與損益（`backtest shadow-fill`、`ComputeStrategyShadows`） | 已部署未觀察（10/29 第一天 Paper 暫停，尚未產生紀錄） | 沿用為每策略的正式虛擬帳本 |
| 帳戶下單、停損輪詢、13:43 歸零、13:44 安全、對帳（`PortfolioRuntime`） | 已實際觀察（10/28 前 Paper） | 沿用；只改「目標部位從單一訊號變成淨值」與「平倉數量可大於 1」 |
| Risk（Go `paperrisk` + Python Risk Tool） | 已實際觀察 | 放寬帳戶口數與總損失上限到 Decision 的值；其他檢查不變 |
| Codex 盤前／盤中 worker、selector 2.0.0、`DailyProposal`、`update-selector`、`select-strategy ai` | 已實際觀察 | **刪除**（取代即刪除；歷史在 Git） |

## 4. 設計（最小必要）

### 4.1 盤前：每個策略自己決定

- 日計畫 4.0.0：`strategy.selection_mode: independent_strategies`，`limits.maximum_total_contracts: <Decision 值>`，`premarket_decision.allowed_actions` 改為 `intents`；去掉 `intraday_decision`（沒有 AI 就沒有建議）。
- 08:15 `premarket` 由 Runtime 自己完成（不開 Codex 容器）：對名單上每個 eligible 策略算固定規則 Regime（權威）＋訊號，得到 `StrategyIntent{strategy, version, side: long|short|flat, contracts: 1, stop_points, signal_binding}`。全部 flat 就是 cash。
- 新的 `PortfolioIntentDecision`（schema 3）取代單一策略 `Decision`：同樣的 `input_binding`（Release、Context SHA、InputSnapshot SHA），內容是 intents 陣列與淨目標 `net_target = Σ(+1 long / −1 short)`，截到 `maximum_total_contracts`。驗證規則與現在一樣：策略身分、凍結訊號、停損距離、限額都重算一次。
- `select-strategy` 只保留 `manual: cash`（Owner 當天強制不做）與 `manual: <id>`（只跑那一個）；`ai` 模式刪除。

### 4.2 盤中：帳戶只持淨部位，策略各自虛擬持倉

- 08:47 `open-daily`：帳戶下單數量 = |net_target − 目前淨部位|，方向照差額；一張委託、一個 `client_order_id`。多空互抵的策略不產生委託。
- 每個 intent 在 Runtime SQLite 成為一筆 `strategy_position`（虛擬，1 口，入場價 = 當日 08:47 的實際成交價；互抵時用同一筆 opening observation 的價格作虛擬入場價，標記 `virtual_fill: true`）。
- 停損：`poll-risk` 每 60 秒對每個虛擬持倉檢查自己的 `protective_stop_points`；某個策略觸發→它的 intent 變 flat→重算 net_target→下差額（只會減少或反向減少曝險）。
- 13:43 `close-day`：帳戶淨部位歸零（一張委託），所有虛擬持倉同時收掉，價格用實際成交價。13:44 獨立安全與對帳規則不變：帳戶實際淨部位必須等於 Σ 虛擬持倉。
- `multidaypaper.Book.Day` 從單一 `*Position` 改為 `[]Position`（每策略一筆）；`NetByContract` 加總；`MultiDay` 槽不動。

### 4.3 記帳與停用

- 每策略正式帳本 = A 的影子紀錄格式，`actual` 欄位改填該策略的虛擬成交（入場、出場、淨點數、TWD）；帳戶實際損益另記。07:45 daily review 同時列「各策略虛擬損益總和」與「帳戶實際損益」，差異（互抵省下的成本、滑價）寫進 review。
- B 自動停用的 `StrategyLedger` 改讀這張正式帳本；規則與基準不變。

### 4.4 Risk 與上限

- Context 新欄位：`maximum_total_contracts`（= Decision 值 N）、`maximum_total_planned_loss_twd`（= N × 4000，仍受 `AggregateLossLimitTWD` 權益÷20 截斷）、`decision_sha256` 指向 §5 的 Decision；Runtime 核對 SHA，不符就拒絕啟動。
- Go `paperrisk`：帳戶總口數上限、平倉數量、開倉數量改讀 Context，不再寫死 1／2；每筆委託數量 ≤ N；總計畫損失 ≤ 上限。Python Risk Tool：`rules/` 的 `max_contracts_per_order` 同步到 N（SHA 綁定檔，隨 Release 改）。
- `rules/tmf-multi-day-paper-1.0.0.yaml` → 1.1.0：`maximum_day_contracts: N`、`maximum_account_contracts: N + 1`。
- 不碰 Broker Tool、Shioaji 路徑、Live 權限。

### 4.5 刪除

Codex 盤前／盤中 worker、`capability_model.go`、selector 檔與 `update-selector`、`DailyProposal`／`rehearse-offsession-selection`／`rehearse-active-selection`（改為 intents 演練）、`paper-day-plan-3.0.0.yaml`、Regime spec 2.1.0 的 `market_agent` 評估者、Host 單元中給 Codex 的 proxy。`OPENAI_API_KEY` 由 Owner 在 Release 後刪除。

### 4.6 主機

目前主機卡在失敗的成對升級且原映像遺失，沒有現成指令能收尾。方案：**依「換機與災難回復」用新 stack 重建**（同一 CloudFormation 範本、新的資料磁碟，不用快照），然後「從零安裝」裝本方案的映像與控制包，`bootstrap` 時帶新 Context。舊機確認新機正常後刪除。這樣不需要任何手工刪檔，也不留任何不可驗證的狀態。代價：EIP 會變（新 stack 配新 IP；模擬帳戶不受白名單影響）。另一個選項是在原機手工清掉 `/srv/aiql`、`/var/lib/aiql-host`、systemd 單元後重裝，保留 EIP，但程序沒有工具保證，不建議。

## 5. 需要 Owner 決定的事

1. 核准本方案（合併本 PR）。
2. **Decision：口數與損失上限**（另開 `workspace/decisions/2026-10-29-independent-strategy-contract-cap.md`，本 PR 合併後我起草、你合併）。建議值：`maximum_total_contracts` = 名單策略數（目前名單 `strategy_count` 4；名單上限 7），`maximum_total_planned_loss_twd` = N × 4000，仍受權益÷20 截斷。要不要改成固定 4 口、或低於名單數，由你定。
3. 主機：新 stack 重建（建議）還是原機手工清除。
4. 影子帳本的「1–2 個月再決定口數」前提由本決定取代；之後口數調整仍只經 Decision。

## 6. 驗證

- 單元與一致性測試：intents 產生（每策略獨立、互抵、截斷）、Book 多持倉、差額下單、單策略停損只減曝險、13:43 全平、Risk 拒絕超限、Context SHA 核對、B 停用讀新帳本。
- `python -B scripts/check-paper.py --json`、`go test ./internal/...`、harness 158、backtest 49。
- `safety-reviewer`（Risk、Execution、Reconciliation、Paper 控制都碰到）；活化前 Owner 另起獨立審查（2026-10-19 決定）。
- 主機：從零安裝後 `rehearse portfolio-validation-<image>` 零委託演練，再跑 1 個真實交易日，核對完成條件 1。

## 7. 估工

| 項 | Agent | Owner |
| --- | --- | --- |
| 4.1 盤前 intents＋固定 Regime 升權威 | 2 天 | — |
| 4.2 多持倉 Book、差額下單、停損、歸零、對帳 | 3 天 | — |
| 4.3 記帳與停用接線 | 1 天 | — |
| 4.4 Risk 與 rules、Context | 1 天 | Decision 合併 |
| 4.5 刪除與文件 | 0.5 天 | 刪 OPENAI_API_KEY |
| 4.6 主機重建＋從零安裝＋Release | — | 約 1.5 小時（我給逐步指令，白名單內的我自己跑） |
| 觀察 | — | 5 個交易日 |

合計 Agent 約 7–8 天，分 2 個 PR（4.1＋4.3 一批；4.2＋4.4＋4.5 一批），每批 CI 全綠＋安全審查。

## 8. Rollback

- 程式：每批 PR 可 revert；Release 前主機不受影響。
- Release 後：回到前一版映像＋控制包（含選擇器）仍可 `migrate-daily`，但 Owner 已表明不回頭；真正的保護是 Risk 上限與 13:43 歸零，不依賴回滾。
- 口數：任何時候可用新 Decision 把 N 改回 1，行為退化成「最多一個策略的淨部位」。
