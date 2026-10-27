# 方案：回測與 Paper 共用同一份策略程式

狀態：**D2 範圍完成**（Owner 2026-10-27 合併方案 PR #139 後開工；9 個 Engine 的共用規則核心與逐日重播測試在 PR #142、#144、#146、#147、#149 合併）。完成條件 5（Owner 主機真實資料新舊輸出比對）仍是 `not_observed`，下一次 Paper Release 前要做；類股相對強弱的剩餘差異改由新版本處理，見 `workspace/plans/2026-10-27-sector-relative-0.1.2.md`。本檔只是 plan-change 方案，不是 Decision，不授予任何 Paper／Live、Risk 或部署權限。

來源：2026-10-27 Freqtrade 借鏡評估的長期項目「統一策略介面」（Freqtrade 的 `IStrategy` 讓回測與實盤跑同一份策略程式碼）。只借「同一份程式」這個想法，不借 Freqtrade「策略自己下單」的架構。

## 1. 目標與完成條件

一句話目標：讓每個可上 Paper 的策略只有**一份**進場判斷程式，`backtest run`（歷史回測）與 `backtest signal`（Paper 每日訊號）都呼叫它，並有自動測試證明兩邊在同一天得到同一個答案；Decision、Risk、Broker Tool 的分工不變。

可觀察的完成條件：

1. 5 個目前取得 Paper 資格的策略所用的 5 個 Engine（§2 表），以及 `backtest signal` 另外支援的 4 個 Engine，都改由同一個策略介面提供進場判斷；`backtest.py` 裡這 9 個 Engine 的 `if engine_id == ...` 分支與重複的 `evaluate_*_signal` 函式刪除（取代即刪除）。
2. 每個已遷移 Engine 都有一個「逐日重播」測試：對回測期間每一天，`signal` 路徑在當天的答案（方向、停損距離、契約、理由）與回測當天的決定完全相同；CI 綠燈。
3. 既有各 Engine 的測試**不改預期值**就全部通過（只允許改 import 路徑）；`backtest run`／`signal`／`strategy evaluate` 的 CLI 輸入輸出契約不變。
4. Go Runtime、Risk Tool、Broker Tool、Paper 控制、`rules/` 中綁定 SHA 的三個檔案：零修改。
5. 用 Owner 主機上的真實歷史資料重播 5 個 Paper Engine，新舊程式的 `run` 與 `signal` 輸出 hash 相同：在 Owner 跑之前是 `not_observed`，而且是下一次 Paper Release 納入本變更的前提。

## 2. 已知事實

| 事實 | 來源 |
| --- | --- |
| `tools/backtest/bin/backtest.py` 28,155 行，213 個頂層函式；`command_run` 約 1,480 行、`research_coverage_profile` 約 2,500 行，都是依 `engine_id` 的 if/elif 長鏈 | `wc -l`、`ast` 掃描 |
| 回測支援 48 個策略 ID、92 個 Engine 識別字串；其中 33 個 research-only、29 個 coverage-only | `SUPPORTED_STRATEGIES`、`RESEARCH_ONLY_ENGINES`、`COVERAGE_ONLY_ENGINES` |
| Paper 每日訊號全部走 Python：Go 的 `strategypapereval` 呼叫 `strategy evaluate --purpose paper`，它再呼叫 `backtest signal`；夜盤由 `papercontrol/capability_night.go` 直接呼叫 `backtest signal` | `tools/strategy/bin/strategy.py` `command_evaluate`、`internal/strategypapereval/adapter.go`、`internal/papercontrol/capability_night.go:223` |
| Go 端只執行**宣告式**的執行契約（進場時間、保護停損點數、13:43 歸零、口數），不重算策略；`agentpaper/frozen_profile.go` 從 hypothesis 的 `execution_contract` 讀取並核對 | `internal/agentpaper/frozen_profile.go:198-247` |
| `backtest signal` 目前支援 9 個 Engine，各自一個分支 | `command_signal`（backtest.py:23863） |
| 曾有一組 Go 版策略引擎（`strategyengine`、`strategyeval`、`strategyrepository` 等），2026-10-21 確認無任何入口可達並刪除 | `workspace/decisions/2026-10-21-architecture-review-remediation.md` |
| Engine Fingerprint 依函式名稱讀 `backtest.py` 的 AST 計算 hash，目前登錄 4 個 Engine，含 Paper 中的 `tx-day-price-shock-night-reversal` | `ENGINE_FINGERPRINT_SPECS`、`build_engine_fingerprint` |
| Repo 內沒有行情資料（`workspace/data` 8 KB）；真實資料只在 Owner 主機 | `du -sh workspace/data` |

目前 5 個 Paper 策略的共用程度：

| 策略（Stage） | Engine | 回測與 Paper 是否共用進場程式 |
| --- | --- | --- |
| `tmf-government-bank-support-sideway-rebound-provisional`（provisional_paper） | `tmf-government-bank-support-paper` | **已共用**：`tmf_paper_candidates.causal_signal` 同時被 `evaluate`（回測）和 `evaluate_daily_open_signal`（Paper）呼叫 |
| `tmf-securities-lending-fee-sideway-rebound-provisional`（provisional_paper） | `tmf-securities-lending-fee-paper` | **已共用**，同上 |
| `tmf-sector-relative-sideway-reversal-provisional`（provisional_paper） | `tmf-twse-sector-relative-strength-sideway-reversal-intraday` | **兩份**：`evaluate_sector_relative_reversal_signal` 與 `evaluate_sector_relative_reversal_intraday` 內的迴圈各寫一次百分位與方向規則 |
| `tmf-foreign-options-agreement-only`（experimental_paper） | `tx-foreign-positioning-global-intraday` | **部分共用**：共用 `_position_features`、`_mechanism_position`，外層各寫一次；靠 `test_foreign_positioning_runtime_parity.py` 守 |
| `tmf-day-price-shock-night-reversal`（experimental_paper） | `tx-day-price-shock-night-reversal` | **部分共用**：共用 `build_price_shock_observations`，`evaluate_price_shock_intraday_signal` 與 `run_price_shock_*` 各自組裝 |

`UNKNOWN`：真實資料上新舊輸出是否逐位元相同（只能在主機驗）；research-only 舊 Engine 未來還會不會被重跑。

## 3. 核心設計

### 3.1 分層（不變的部分）

```
策略介面（本方案）  →  strategy evaluate   →  Portfolio／selector  →  Risk Tool  →  Broker Tool
只回答「今天該做什麼」   Stage、Regime 閘門      選一個或 cash           授權或拒絕     唯一券商出口
不碰口數、資金、下單      （不變）                 （不變）                 （不變）       （不變）
```

策略只產生「意圖」（方向、理由、停損距離、契約、執行時間），沒有口數、資金、Risk 或下單能力。Market Agent Regime 閘門與 Stage 檢查留在 `strategy evaluate`，不放進策略。

### 3.2 介面（Python，放 `tools/backtest/lib/strategy_api.py`）

```python
class FrozenStrategy(Protocol):
    engine_id: str
    def validate(self, strategy: dict, config: dict) -> None: ...          # 凍結參數與樣本契約核對
    def data_requirements(self, strategy: dict, config: dict) -> DataNeeds: ...  # 要哪些資料、從哪天起
    def decide(self, view: CausalView, day: date) -> Intent: ...           # 唯一的進場判斷
    def execution(self, strategy: dict) -> ExecutionContract: ...          # 宣告式執行規則
```

- `CausalView`：包住所有資料序列，只回傳決策截止時點以前的資料；讀到截止點以後就丟例外。這把現在各 Engine 手寫的「只用前一日」規則變成框架強制，也為 Freqtrade 借鏡的第 1 項（Lookahead 檢查）留好接點，但該項不在本方案範圍。
- `Intent`：`side`（long／short／cash）、`reason`、`signal_date`、`contract`、`protective_stop_distance_points`、選填 `opening_gap_guard`。欄位對應現有 `backtest signal` 輸出，**不新增欄位**。
- `ExecutionContract`：讀既有 hypothesis／strategy YAML 的 `execution_contract` 欄位（進場時間、停損點數、歸零時間、口數、最少到期交易日），與 Go `frozen_profile.go` 讀的是同一份資料。

### 3.3 兩個 Runner

- **回測 Runner**：逐個交易日建 `CausalView` → 呼叫 `decide` → 用依 `ExecutionContract` 的共用撮合模擬（日盤固定停損＋定時歸零、夜盤 05:00 歸零）算成交與損益 → 輸出現有的 `period_log`、`round_trip_log`、`metrics` 格式。
- **Signal Runner**：只對 `as_of` 一天建 `CausalView` → 呼叫同一個 `decide` → 轉成現有 `backtest signal` 的 JSON。

兩者都由一個登錄表 `STRATEGIES: dict[engine_id, FrozenStrategy]` 分派，取代 `command_run` 與 `command_signal` 裡對應 Engine 的分支。

### 3.4 不做的事

- 不把策略搬到 Go，也不讓 Go 呼叫新的 Python 入口：Go 本來就只執行宣告式契約，這條邊界是對的。
- 不改 CLI 契約、不新增 CLI 命令（「新增或改變外部 CLI Contract」是 Owner 決定，本方案刻意避開）。
- 不碰 `research_coverage_profile` 與 `command_coverage` 的長鏈：它們是研究前的資料覆蓋檢查，不是 Paper 會跑的程式，留給之後依 §5 D1 的結果處理。
- 不重跑、不改寫任何歷史 Validation、Qualification 或 Evidence。
- 不做 Hyperopt、Lookahead 檢查、Telegram（Owner 已說 Telegram 不做）。

## 4. 遷移步驟（每步一個可單獨合併、可單獨 `git revert` 的 PR）

| PR | 內容 | 為什麼這個順序 |
| --- | --- | --- |
| 1 | `strategy_api.py`（介面、`CausalView`、`Intent`、`ExecutionContract`、日盤撮合模擬、登錄表、逐日重播測試工具）；遷移政府銀行支撐與借券費兩個 Engine（`tmf_paper_candidates`） | 這兩個本來就共用 `causal_signal`，風險最低，用來驗證介面本身 |
| 2 | 類股相對強弱（`tmf-twse-sector-relative-strength-...`）：合併兩份百分位規則成一份 `decide` | 目前真正有兩份程式的 Paper 策略，收益最大 |
| 3 | 外資選擇權一致（`tx-foreign-positioning-global-intraday`）；`test_foreign_positioning_runtime_parity.py` 改由通用逐日重播測試取代後刪除 | 含開盤跳空閘門與 0846 觀測，欄位最多 |
| 4 | 日盤價格衝擊夜盤反轉（與同家族的日盤、跨 Session 兩個 Engine 一起）；夜盤撮合模擬；Engine Fingerprint 改為登錄「檔案＋函式」，`behavior_version` 不變，新舊 fingerprint 對照寫進 PR | 唯一的夜盤 Paper 策略，也唯一受 Fingerprint 綁定 |
| 5 | `tx-directional-carry`、`tx-prior-day-carry-intraday`：`signal` 支援但目前無 Paper 資格 | 收尾 `command_signal` 的最後兩個分支 |
| 6 | 刪除 `command_signal` 的舊分支與 `evaluate_directional_carry_signal`、`evaluate_prior_day_intraday_signal`、`evaluate_price_shock_intraday_signal`；`CLI.md` 註記新登錄方式；新 Engine 一律走介面（Repository hygiene 測試擋住新的 `engine_id ==` 分支） | 完成條件 1 |

每個 PR 的驗證：

- 該 Engine 既有測試不改預期值全部通過；新增逐日重播測試。
- `python -B -m unittest discover -s tools/backtest/tests`、`tools/strategy/tests`；`go test ./tests/repositoryhygiene/...`。
- PR 說明附「主機重播指令」：Owner 有空時在主機跑，比對遷移前後同一區間 `backtest run` 與每日 `backtest signal` 輸出的 hash。未跑前在 PR 中寫 `not_observed`，不阻擋合併（Paper 目前停止），但**阻擋**下一個納入它的 Paper Release。
- 這是 Paper 會執行的訊號程式（不是 Risk、Broker、Execution 或 Paper 控制），依 `CLAUDE.md` 不強制 `safety-reviewer`；PR 4（夜盤，涉及 Paper 實際下單時間的訊號）仍會跑一次 `safety-reviewer` 作為保守做法。

## 5. 需要 Owner 決定

**D1：沒有 Paper 資格的約 40 個舊研究 Engine 怎麼處理？** → **Owner 2026-10-27 選 A**（專案對話的決定卡）：只遷移 9 個有訊號路徑的 Engine，舊研究 Engine 等下次研究用到時才遷移。

| 選項 | 結果 | 代價 |
| --- | --- | --- |
| A. 只遷移 9 個有訊號路徑的 Engine；新策略一律用新介面；舊研究 Engine 等到下次被研究重新用到時才遷移 | `backtest.py` 先減少一部分（粗估 2,500～3,500 行，實際以 PR 為準）；舊研究仍可原樣重跑 | 檔案裡新舊兩種寫法並存一段時間 |
| B. 全部遷移 | 最整齊，`command_run` 長鏈完全消失 | 估工再加 60～90 小時；大多是已淘汰、不會上 Paper 的策略 |
| C. 遷移 9 個，並刪除已被研究淘汰、不在 `strategies/library` 的 Engine | 檔案最小 | 這些研究結果之後無法用目前程式重現（Git 歷史仍在）；淘汰清單要另外逐一確認 |

建議 A：完成條件只需要 Paper 會跑的程式統一；B 的工時大多花在不會上 Paper 的策略，C 是不可逆的研究取捨，應等需要時再決定。

**D2（實作中發現，Owner 2026-10-27 在專案對話選定）**：除政府銀行與借券費外，其餘 Engine 的回測與 Paper 在邊角情況本來就規則不同（到期日、長假、資料缺漏、分 K 開盤），合成單一 `decide()` 必然改到其中一邊的行為。Owner 選「共用規則核心＋列明差異」：

- 不改任何策略行為；把兩邊重複的判斷規則抽成同一份，兩邊都呼叫它。
- 每個 Engine 新增逐日重播測試，明確排除列明的已知差異，其餘每天答案必須相同；差異記在 issue（類股相對強弱：#143）。
- 完全共用單一 `decide()` 只在策略本來就要出新版本時做（例如類股相對強弱 0.1.2，Owner 已選擇讓 Paper 改成和回測一致）。
- 因此完成條件 1 改為：9 個 Engine 的回測與 Paper 不再各寫一份同樣的規則，且由逐日重播測試鎖住；`command_run`／`command_signal` 的分派整理（原 PR 6）只在能刪除重複程式時才做。

## 6. 估工（Agent 有效開發時間）

| 項目 | 時間 |
| --- | --- |
| PR 1（介面＋兩個 Engine＋重播工具） | 6～8 小時 |
| PR 2、3、4 | 各 4～6 小時 |
| PR 5、6 | 各 2～3 小時 |
| 合計 | 約 26～37 小時 |

另計：CI 等待；Owner 在主機跑重播比對（每個 PR 約 10 分鐘，可集中一次）；之後的 Paper Release 與交易日觀察不在本方案範圍。

## 7. Rollback

每個 PR 只動 `tools/backtest/`（及 PR 4 的 Fingerprint 登錄、PR 6 的 `CLI.md` 與 hygiene 測試），單一 `git revert` 即可還原。Paper 目前停止，`workspace/releases/paper-current.yaml` 為 `installed: false`，合併不會影響任何執行中的 Paper；下一個 Paper Release 是否包含這些 PR 由當時的 `/deploy` 流程決定。

## 8. 風險

- **訊號悄悄改變**：最大的風險。以「既有測試不改預期值」＋「逐日重播」＋「主機真實資料新舊 hash 相同」三層守住；任一層不同就停在該 PR，不調整預期值去配合。
- **Fingerprint 值改變**：PR 4 起，搬動函式會讓 fingerprint 值變動。行為版本不變，PR 中附新舊對照；沒有任何 Validation 或 Qualification 自動比對這個值（已查 `ops`、`strategy` CLI）。
- **範圍擴大**：遷移途中若發現某 Engine 的回測與 Paper 判斷其實不一致（不是重構造成，而是原本就不一致），停下回報，不在遷移 PR 裡順手修；那是策略行為改變，要另走新版本。
