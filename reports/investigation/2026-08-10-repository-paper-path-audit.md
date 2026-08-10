# Repository 實際狀態與 Experimental Paper 路徑調查

## 結論先行

截至 `2026-08-10 20:25:23 +08:00`，目前真正阻塞不是「QA 是否太嚴」這一個問題，而是三件事同時存在：

1. 使用者目標中的「Shioaji Paper」與目前核准的 Operating Scope 不同。Repository 現行正式 Paper 是本地 Go Paper Ledger；Shioaji 只被批准作 production market-data read-only 來源，`simulation` 也明確關閉。
2. Go Runtime 尚未形成可產生非零 Paper 風險的完整正式鏈路。現有 Go Candidate 會對任何非零 target fail-closed；Go Risk 尚未接正式 Risk CLI／canonical Risk evidence；Go Service 目前仍是受限的 pre-canary zero-transaction smoke，production Trigger Handler 尚未接上。
3. 最近 QA 只證明 Windows Service 同身分零交易 smoke 通過，並未證明 Agent → Go Runtime → Risk → Broker → Paper → Review 已跑通。最新 Operational QA Decision 仍是 `unknown`、`can_enter_canary: false`、`can_be_operational_ready: false`。

因此，對「治理正在延遲進入 Experimental Paper」的判斷是：**部分成立，但尚不足以支持刪減必要治理**。治理確實已形成顯著工程表面與交付延遲；然而目前最直接的 blocker 是 scope／執行語義不一致，以及 Runtime 的正式 Risk／Paper Broker／Trigger seam 尚未完成，不是單純把 QA gate 放寬就能解決。

## 調查範圍與可信度

- 依 `AGENTS.md` 先讀取活動 Context、Policy、Rules、Paper workflow、Release／QA workflow、角色權限與告警 triage 規則。
- 依告警 triage 要求記錄分析時間：`analysis_as_of = 2026-08-10T20:25:23.3166542+08:00`，時區 `Asia/Taipei`。
- 使用目前工作樹、`HEAD`、最近 Git log、CLI 契約、Go source、Release／QA／Incident／Evidence artifacts 交叉核對。
- UNKNOWN 代表目前 repository 證據不足，不能推論「已發生」或「未發生」。
- 目前 `main` 的 `HEAD` 與 `origin/main` 在調查開始時同為 `995fa1f`；工作樹有 818 筆變更／未追蹤項目，包含使用者或並行流程的 Gmail、Operational Alert、Automation、QA、Release 與 Evidence 變更。本次調查未修改這些既有變更。

## 目前核准的實際範圍

活動 Context 是 `experimental-paper-tmf-intraday` v1.4.0，核心欄位為：

| 項目 | 目前證據 | 判讀 |
|---|---|---|
| 市場／商品 | Taiwan futures / TMF | 有明確範圍 |
| 模式 | Paper、Experimental Paper；Live false、real capital false | 可做實驗 Paper，但不代表已 operational-ready |
| Paper Broker | `local_Go_paper_ledger_only` | 本地事件鏈，不是 Shioaji 券商 Paper |
| Shioaji | `production_market_data`、read-only login；account queries/trading/subscribe trade false | 只可取得行情與 Session evidence |
| Simulation | `false` | 目前沒有核准的 Shioaji Simulation 路徑 |
| Required sessions | day、night、cross-midnight | day-only Context 不能縮減平台 required scope |
| Live | false；Risk reject 不可覆寫；Broker 是唯一券商出口 | 必須保留 |

這個範圍不是由目前程式慣例推定，而是由 `workspace/governance/operating-scope/ai-quant-lab-tmf-paper-1.6.0.yaml`、Context 與 2026-08-09 Go Runtime architecture decision 固定下來。若目標真的是 Shioaji Simulation，不能把它當作目前 Scope 的小修；需要新的人類 Scope／Broker／Mode 決定、影響掃描與完整 operational release。

## 最近演進：方向不是停滯，而是從治理硬化轉向 Go Runtime

最近 Git 演進大致分三段：

1. 7 月底至 8 月 8 日：大量 automation contract、schema、parent-child、release、decision-impact、handoff、QA 與 evidence 治理硬化。
2. 8 月 9 日：Go Runtime foundation、strategy engine parity、offline runtime、paper runtime candidate、TMF Paper lifecycle 與 Risk／Paper ledger seam。
3. 8 月 10 日：Windows Service Phase 3b／3c、zero-transaction smoke、Gmail／Operational Alert offline core。

從 checkpoint commit `6a2b9ab` 到目前 `HEAD`，Git diff 為 1,644 files、約 190,383 insertions、6,542 deletions。變更表面中 `workspace` 佔 1,367 個檔案；另有 `workspace/release-preflight` 790、`workspace/qa` 112、`workspace/decision-impact-scans` 133、`workspace/handoffs` 59。這證明治理／Evidence 表面確實膨脹，但行數不是阻塞的充分證據；要看它是否轉化成可執行 Paper cycle，必須看下面的鏈路。

## Agent → Go Runtime → Risk → Broker → Paper → Review 鏈路

### 1. Agent／Strategy：已有可測試假設，尚無合理 Edge 的 forward 證據

目前兩個 active TMF day strategy 已被標為 `eligible_for_experimental_paper`：

- `tmf-prior-day-carry-intraday-0.1.0`
- `tmf-prior-day-price-shock-intraday-reversal-0.1.0`

它們都有 realistic-cost backtest、deterministic signal、portfolio eligibility 與 local Paper chain 的資格證據，但 qualification 明確說明：歷史結果仍是 exploratory，沒有 independent OOS，也沒有 forward Paper evidence。

現有 realistic-cost 指標只可作排序線索，不能作 Edge 結論：

| Strategy | Round trips | Win rate | Sharpe | Max drawdown | Evidence 性質 |
|---|---:|---:|---:|---:|---|
| Carry | 60 | 55.0% | 0.716 | -5.99% | 歷史 exploratory |
| Price shock reversal | 30 | 66.7% | 1.318 | -3.57% | 歷史 exploratory |

Price-shock reversal 的先驗排序較好，但 `Edge = UNKNOWN`，不能因 Sharpe 或 win rate 宣稱合理 Edge。Repository 內目前沒有足夠新的 Paper observations 來更新這個判斷。

### 2. Go Runtime：目前主要是 Offline Replay，不是 Paper Runtime

程式證據顯示：

- `internal/runtime` 明確宣告是 offline deterministic trading runtime，無 clock、storage、network、broker capability。
- `internal/integratedruntime` 以 Manifest 的 `Replay` 物件注入 `portfolio_target`、`risk_decision`、`simulated_receipt`、`simulated_reconciliation`；這是 replay adapter，不是正式 Risk／Broker 呼叫。
- `internal/toolclient` 目前的 production adapter 只接 Strategy 與 Market read-only CLI；沒有 Risk／Broker adapter。
- `internal/runtime/paper_candidate_ports.go` 的 Candidate Risk port 對非零 target 固定回 `operational_qa_required`／deny。這是刻意的 fail-closed，不是已通過 Paper entry 的正常交易路徑。
- `internal/paperrisk/decision.go` 是不可變輸入包裝器；它不執行正式 Risk Tool。
- `internal/paperbroker/ledger.go` 是本地可重播 Paper ledger；沒有實際券商連線。
- `cmd/quant-runtime-service/main.go` 目前可載入 release-bound pre-canary QA smoke candidate，但尚未將 production Trigger Executor／Handler 接到日夜盤 schedule request resolver。

所以「Go Runtime 已經把正式交易鏈接起來，只差治理放行」不符合目前 code evidence。正式交易 seam 還沒有完成。

### 3. Risk：Python CLI 契約存在，Go 正式路徑尚未消費它

Risk CLI 具備 context／policy／snapshot／gate 驗證、不可覆寫的 reject、execution authorization 與 paper-only 限制。它符合必要安全邊界。

但目前 Go Runtime 的實際 Risk path 是 replay／typed decision／side-effect-free policy evaluator，沒有從 canonical Risk CLI 取得新的 authorization artifact。這使得 Go Runtime 雖然可以離線驗證風控邏輯，卻不能據此宣稱已通過「正式 Risk Tool → Paper Broker」鏈路。

### 4. Broker：安全存在，但目前是本地 Paper，不是 Shioaji Paper

Broker CLI 的 `paper-*` lifecycle（settle、monitor stops、close EOD/session、snapshot、reconcile）具備 protective stop、EOD flat、partial fill fail-closed、append-only event chain 等安全約束；`execution-submit` 也要求 Risk authorization。

但 Broker CLI 同時明確記載：

- `paper-*` 不登入 Shioaji，`production_accessed: false`。
- `broker buy/sell/cancel` 尚未實作。
- Simulation 是另一個隔離模式，且目前 Context 將其關閉。

因此目前安全可行的 Paper 是「本地 ledger Paper evidence」，不是「送到 Shioaji Paper account」。兩者不能在報告中混稱。

### 5. Review／Evidence：有治理證據，但缺真正的新 Paper cycle

最新 RC2 QA 的實際結果是：

- formal Windows Service same-identity runtime smoke：`passed`。
- requirements／contract／CLI/database／offline replay：`unknown`。
- fault injection／no-cycle watchdog／independent alert delivery：`unknown`。
- accelerated day/night/cross-midnight E2E：`unknown`。
- canary entry：`false`。
- operational ready：`false`。

最新 Operational QA Decision 列出五個 blocker：post-plan requirements／CLI／offline replay evidence、independent alert delivery receipt、fault injection／watchdog、day/night/cross-midnight E2E、fresh legacy automation paused observation。

此外，Repository 中可見的最近 persisted Paper／execution 證據仍主要停在 7 月 24 日至 8 月 1 日附近：runs、broker、execution authorization、risk decisions、signals 沒有形成 8 月 10 日前後的新完整 Paper cycle。這代表「最近沒有產生新 Paper evidence」在 repository evidence 上高度可疑；但是否有未封存、未提交或外部執行的 Paper 行為為 `UNKNOWN`。

## 治理是否過重：證據化判斷

### 不應刪掉的治理

目前 incident 證據證明部分治理抓到了真問題：

- RC1 Windows Service smoke 因 process 結束過早而無法被 inspector 觀察；RC2 以明確 SCM handshake 修正後才通過。
- 7 月 31 日 RC9 在 pre-claim verify 發現 Ops／Report hash drift，未建立新的 Runtime Cycle 並 fail-closed。
- 7 月 30 日 premarket 缺 formal Handler／audit block 時維持 cash、停止新風險，沒有 Risk／Broker 交易。

這些不是純文書摩擦，而是 identity、artifact integrity、handler availability 與 exposure safety 的真實故障。Risk reject 不可覆寫、Broker 唯一出口、secret 邊界、Live off、fail-closed、同身分 smoke 與 required-session coverage 應保留。

### 確實可能過重的地方

治理膨脹有三個可觀察症狀：

1. 在正式 Trigger Handler、Go Risk adapter、Paper Broker adapter 尚未完成前，先累積大量 release／QA／decision-impact／handoff／audit artifact。
2. Legacy 11-automation contract、Windows Service contract、Go Runtime candidate 與多層 evidence sink 同時存在，增加 hash／binding／drift 的維護面。
3. Release Gate 目前要求 day/night/cross-midnight 與多輪 QA，然而最基本的 Agent-to-Go-to-Risk-to-Paper vertical slice 尚未能產生非零 local Paper event。

這表示應該停止新增治理層，將既有治理當作固定安全底線，改以一個最小可驗證 vertical slice 驗證核心路徑。這不是放寬 release，也不是直接啟用 Canary。

## 真正 blocker 排序

### P0：先決定 Paper 語義

「Shioaji Paper」目前沒有與 active Scope 相容的明確定義：

- 若指本地 Go Paper + Shioaji read-only market data，這是目前核准、風險較低、最快可取得 forward evidence 的方向。
- 若指 Shioaji Simulation／券商端 Paper，這是新 mode／broker scope，不得從現有 `simulation:false` 或 local ledger 沉默推定出來。

### P0：Go 正式鏈路缺三個 seam

1. Trigger Handler／request resolver 尚未將正式 schedule request 交給 Go Runtime。
2. Go Risk 尚未消費 canonical Risk Tool／authorization evidence。
3. Go Paper Broker／Reconciliation 尚未從正式 cycle 產生可 review 的非零 local Paper event。

### P1：Operational QA 尚未能證明 release

五項 blocker 仍是 `unknown`，且同一 release 尚未具備 required sessions、fault／alert、legacy pause 與完整 replay evidence。因此不能把 current RC2 稱作 operational-ready。

### P1：策略 Edge 尚未被 forward evidence 驗證

目前只有兩個可研究候選與歷史 exploratory metrics。沒有 OOS／forward Paper 結果時，最合理結論是 `Edge UNKNOWN`。

### P2：驗證與工作樹可重現性

- Go tests 與 `go vet ./...` 通過。
- 高風險 Python test files 以直接 `python file.py -q` 執行並通過，但 `python -m pytest` 因環境未安裝 pytest 而無法執行；Python full-suite status 為 `UNKNOWN`，不是 pass。
- 工作樹有 818 筆變更／未追蹤項目，會降低「目前最新 Release／QA 證據可否由乾淨 HEAD 重現」的可信度。這是 repository hygiene blocker，不是交易風險已發生的證據。

## 最合理的下一步

我的建議是：**先不改 Risk、Broker、Secret、fail-closed 或 Live 邊界，也不再新增一層治理；先凍結 Scope，做一個只針對目前核准 local Go Paper 的最小 vertical slice。**

具體順序：

1. 人類先明確選定語義：暫定建議為「production read-only Shioaji market data + local Go Paper Ledger」，並停止使用會讓人誤以為可送 Shioaji 的「Shioaji Paper」稱呼。
2. 在現有 approved scope 內，只補 Go Trigger Handler／request resolver、canonical Risk adapter 與 local Paper Ledger／reconciliation 的最小閉環；先以一個 TMF day cycle 做 development／milestone evidence，仍維持新風險與 Canary disabled，直到既有 Operational Release Gate 完成。
3. 用既有兩個 strategy，不新增策略與新 framework；以 price-shock reversal 作為較高先驗排序的候選，但不宣稱它有 Edge。由既有 Portfolio policy 決定是否選擇，並以 forward Paper observations 更新判斷。
4. 僅在該 vertical slice 產出真實、不可變、可 review 的 Market → Signal → Portfolio → Risk decision／authorization → local Paper event → reconciliation → Report 後，再決定完整 required-session QA 是否值得繼續投入。
5. 若第 1 步選擇 Shioaji Simulation，停止上述實作，先建立新的 Scope／Broker／Mode 人類決定與 impact scan；不應偷偷把現有 local Paper 或 production read-only route 當作替代品。

## 需要你被迫回答的問題（grill）

1. 你說的「Shioaji Paper」究竟是：
   - A. 本地 Go Paper Ledger，行情來自 Shioaji production read-only；還是
   - B. Shioaji Simulation／券商端 Paper execution？

2. 如果是 A，你是否接受在完整 day/night/cross-midnight operational QA 未完成前，只做「新風險仍關閉的 development／milestone vertical slice」，用它證明最小閉環，而不是宣稱已可 Canary？

3. 如果是 B，你是否願意承認這是新的人類 Scope／Broker／Mode 決定，而不是要求 Agent 從現有 `simulation:false` 自行推導？

4. 你要優化的第一優先到底是：最快取得 local Paper forward evidence，還是保留「正式 Go Runtime 一次到位、通過所有 session QA 才開始」？兩者目前不是同一條最短路徑。

在沒有回答第 1 題前，不應再投入新的 Release／QA 工程，也不應修改任何交易安全邊界。
