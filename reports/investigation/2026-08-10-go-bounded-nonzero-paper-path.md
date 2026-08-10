# Go Runtime 第一筆 bounded nonzero local Paper 路徑分析

## 結論

`analysis_as_of: 2026-08-10T20:53:16.2030836+08:00`

目前沒有任何 production call path 能實際完成：

```text
Agent Decision
→ Go Runtime
→ Risk
→ local Paper Broker
→ Reconciliation
→ Review
```

真正 blocker 不是「尚未跑完三個 Session QA」，而是目標鏈路仍由三條互不相接的路徑構成：

1. Service／Scheduler 路徑呼叫 `integratedruntime.Run`，其 Risk、Receipt、Reconciliation 全由 manifest 的 `replay` 欄位注入。
2. Paper Candidate 路徑對 nonzero target 固定回 `operational_qa_required`，而且 Execution 使用缺少 TMF 成交語義的 generic in-memory ledger。
3. 較完整的 Go TMF Risk、TMF Paper lifecycle、SQLite journal 與 projection 已存在，但目前只有測試或獨立 Module 呼叫，未接到 Runtime Caller。

因此，最短安全路徑不是刪掉一行 `operational_qa_required`，也不是先完成 Windows Service 全套 Operational Release；而是建立一個 bounded day Paper Runtime Module，將既有正確 Module 串成單一深 Interface，再做只涵蓋第一筆 local Paper 所需風險的 focused release gate。

## Source-level call graph

### 目前 Service 路徑

```text
quant-runtime-service
→ runtimetask / runtimeexecutor
→ integratedruntime.Run
→ Market + Strategy production adapters
→ ReplayAdapter(PortfolioTarget, Risk, Receipt, Reconciliation)
→ runtime.Run(offline_rehearsal)
```

這條路可驗證 scheduler、manifest、cycle 與 offline evidence，但不能產生可信 nonzero local Paper。`ProductionServiceTriggerExecutor` 即使接上 resolver，仍會呼叫同一個 replay-based `integratedruntime.Run`。

### 目前 Paper Candidate 路徑

```text
paperruntime.CandidateCaller
→ runtime.NewPaperCandidatePorts
→ candidateRiskPort
→ generic LocalLedger.Submit / Settle
→ generic Reconcile
```

限制：

- `candidateRiskPort.Decide` 對 allowed decision 與 nonzero target 仍固定 deny。
- `JournaledCandidateCaller` 只接受 `no_trade`、`risk_rejected`、零 Execution call 與零 position。
- generic ledger 沒有 contract、LMT touch、market evidence、protective stop、費用、EOD flat 或 order-bound Risk Authorization。
- generic execution 在同一 timestamp 直接 Submit 後 Settle，不是可信 Paper fill。

### 已存在但尚未接線的正確 Module

```text
paperrisk.EvaluateTMFPolicy13
paperbroker.SubmitTMF / SettleTMF
paperbroker.MonitorTMFStop / ForceFlatTMF / SnapshotTMF
paperruntime.JournaledTMFLedger
opsruntime.JournalTMFAudit / TMFProjection
```

這些 Module 已具備一口 TMF、LMT touch、protective stop、保守費用、日夜盤時間、hash-linked audit、SQLite event/outbox 與 final-zero projection 的大部分基礎。相關 targeted Go tests 全部通過。

## 真正必須先完成的安全 blocker

### S1. Go Runtime 必須消費不可變 Agent Decision，而不是 replay target

目前 Go Runtime 沒有 production reader 會讀取 Portfolio Artifact／Risk Proposal；`integratedruntime` 直接從 manifest 接受 `portfolio_target`。

首筆 Paper 前至少必須：

- 讀取並 SHA-256 綁定既有 Portfolio Decision／Risk Proposal。
- 驗證 task、mode、product、strategy、contract、side、quantity、LMT、ROD、limit、protective stop、planned loss 與 EOD flat。
- 限制 quantity 恰為 1，且 target 必須與 Agent Decision 完全一致。
- Runtime 不得重新發明 Portfolio Decision，也不得接受裸 target。

### S2. Risk Authorization 必須綁定 exact order、cycle 與有效期

`EvaluateTMFPolicy13` 的絕對上限邏輯可重用，但目前 `paperrisk.Decision` 只保存 allowed、reason、evidence 與 risk state；Broker 只檢查 `Allowed()` 與 evidence present。

這代表同一個 allowed Decision 理論上可被拿去搭配另一組 limit／stop／side。首筆 Paper 前必須建立不可變、不可覆寫的 order-bound Authorization，至少綁定：

- Context／Policy／Agent Decision／Risk Proposal SHA-256。
- cycle、trading date、session、strategy、contract。
- side、position effect、quantity、limit、protective stop、planned loss、estimated margin。
- issued-at、expires-at 與 bounded-run capability。

Broker 必須重新比對 exact order 與 TTL；只驗證 `Allowed()` 不足以安全放行。

### S3. 必須有可供首筆 Risk 評估的 verified zero-position snapshot

`EvaluateTMFPolicy13` 要求 source=`broker`、verified、non-fixture、15 分鐘內的 snapshot。可是目前 Go `SnapshotTMF` 要求先存在 last order／risk evidence，無法建立第一筆交易前的空帳戶 snapshot。

首筆 Paper 前需要一個由 local ledger + persisted journal 產生的 pre-trade snapshot：

- position 0、open order 0。
- initial equity 200,000、available margin、high water 與現行 loss state。
- source=`broker` 的 local-paper 語義、non-fixture、immutable evidence identity。
- 若 prior cycle 未完整、event chain 無法驗證或存在 unresolved exposure，拒絕新風險。

### S4. Runtime 必須改接 TMF lifecycle，不得使用 generic ledger

nonzero path 必須使用：

```text
SubmitTMF
→ SettleTMF with immutable Market Evidence
→ MonitorTMFStop
→ ForceFlatTMF at EOD when still open
→ SnapshotTMF
→ TMFProjection + DayTerminalZero
```

每個 mutation 都必須經 `JournaledTMFLedger` 寫入 SQLite event chain／outbox。Journal 寫入失敗後禁止後續新風險。

### S5. 必須處理跨時間 lifecycle 與 incomplete-run interlock

可信 Paper 不能在提交當下假造 fill；order 必須在事前產生，之後以 quote 或完整 session evidence 使用固定 touch model 結算。

最短實作是單一 bounded Go process 從盤前持續到盤後，持有同一個 Journaled TMF ledger。第一筆試驗可延後完整 crash-resume，但必須：

- 每個 broker mutation 先持久化。
- process crash／cancel 後將 cycle 視為 incomplete／failed-closed。
- restart 時若 persisted chain 顯示 unresolved order／position，阻止任何新 risk。
- 不得以空的新 in-memory ledger 假裝 prior exposure 不存在。

因為 local Paper 沒有外部資金曝險，第一筆試驗可以在 crash 時直接失去 eligibility，而不必先完成自動恢復；但 incomplete-run interlock 不能延後。

### S6. 完整 Evidence 必須以 final-zero 為交易終態

目前 generic runtime 在 open position 與 target 一致時即可標示 `reconciled`／`completed`。這不適合 EOD-flat 策略。

首筆可信 Evidence 至少要求：

- Agent Decision、Risk Authorization、Market Evidence 與每個 TMF audit event 的 SHA-256。
- order submitted／filled-or-expired、stop checked、force-flat-if-needed、snapshot。
- `TMFProjection.Position == 0`。
- `TMFProjection.DayTerminalZero == true`。
- event chain 與 artifact outbox 完整。
- Agent Review 明確區分策略結果、執行結果、風控結果與流程結果。

Review 可由 Agent 在 Runtime 完成後執行；不必先建立自動化 Review Engine。

### S7. 需要 focused bounded-paper verification，而不是零驗證

第一筆 nonzero 前的最小驗證集合：

- exact Agent Decision／order binding 正向與 tamper tests。
- stale／fixture／future snapshot、Risk reject、TTL expired、wrong order tests。
- LMT 未觸及、觸及成交、同日 stop、EOD force-flat tests。
- journal failure 後禁止新 mutation。
- process interruption 後 incomplete cycle 阻止新 risk。
- 一個完整 day nonzero offline replay，最後 position 0、audit chain valid。
- 一次實際 bounded Go process smoke，確認只存取 local Paper 與 read-only Market evidence，沒有 Shioaji trading／Live capability。

這個 focused gate 應由未參與實作者複核，但不需要先跑 night、cross-midnight、Gmail delivery 或三個完整市場週期。

## 可以延後的 Operational／Governance 工作

在不宣稱 Windows Service Canary 或 `operational_ready` 的前提下，下列項目不是第一筆 bounded day Paper 的必要條件：

- Windows Service SCM 安裝、Automatic start、正式 scheduler identity。
- `ServiceRequestResolver` 與全年 finite schedule。
- night／cross-midnight E2E。
- 三個連續完整市場週期。
- no-cycle watchdog、missing-start retry 與多程序恢復。
- 自動 crash resume／ledger reconstruction；第一筆可用 fail-closed invalidation 取代，但不能缺 incomplete interlock。
- Gmail production delivery receipt；本地 outbox 與 Codex 可見異常足夠。
- legacy Automation migration／deletion。
- ProgramData apply／rollback、Canary promotion、operational-ready report。
- 完整全域 Decision Impact／Handoff／historical Evidence 重掃；只需這個 bounded slice 的固定 Scope 與 targeted impact scan。
- 自動化 Review／Live Evidence Sufficiency engine。

## 現行治理造成的政策 blocker

`rules/platform-development-verification-stages.md` 與目前 Operating Scope 把任何 Paper／Risk／Broker effect 都歸入完整 `operational_release`，並要求 day／night／cross-midnight E2E 與 independent Operational QA。這是目前 repository 的有效規則，Agent 不能自行忽略。

若要採用上述最短路徑，需要人類明確批准一個較窄的 release class，例如 `bounded_paper_evidence`：

- 只允許 manual／finite Go process。
- 只允許 TMF day、一個 trading date、一口、local ledger。
- Live／Simulation／Shioaji order capability 固定 absent。
- 只在 focused gate passed 後允許一次 nonzero run。
- 不取得 Canary／Service／operational-ready 資格。
- 任一 binary、Context、Policy、Decision 或 capability hash 改變即失效。

這不是取消治理，而是把「第一筆 local Paper evidence」與「持續營運成熟度」分成兩個不同 Gate。

## 建議的最短實作順序

1. 凍結一個 bounded day Paper Interface：`Run(ctx, request) -> Result`。Request 只引用 immutable Agent Decision、Context、Policy、one-shot capability 與 Evidence paths。
2. 實作 Agent Decision reader／validator 與 order-bound Risk Authorization。
3. 補 pre-trade zero snapshot 與 incomplete-cycle interlock。
4. 將 Runtime 改接 `JournaledTMFLedger` 的完整 TMF lifecycle。
5. 以單一 finite Go process 跑盤前至盤後；先不接 Windows Service。
6. 產出 final-zero projection 與 immutable runtime evidence。
7. 執行 focused independent verification；通過後才跑第一筆 bounded local Paper。
8. 第一批 Paper evidence 有價值後，再回來完成 Windows Service、night／cross-midnight、watchdog、alert 與三週期 Canary。

`codebase-design` 的影響是：不再替每個缺口增加獨立治理層或新 CLI，而是在 Go Runtime 與現有 TMF Module 之間建立一個深 Interface；Clock、Market Evidence source、journal store 是內部 seam，呼叫者只需要理解一次 bounded run。

## 需要人類回答的剩餘取捨

1. 第一筆 Evidence 的「Go Runtime」是否接受 manual／finite Go process，還是必須是 Windows Service 同身分？後者會把 SCM、resolver 與至少 day-session Service E2E 變成真正前置條件。
2. 第一筆 bounded run 若 process crash，是否接受該 cycle 直接 `failed_closed`、證據作廢、禁止下一筆，先不做自動恢復？
3. Market Evidence 是否可由已批准 Market Tool 先產生不可變 artifact，再由 Go Runtime 讀取驗證？若要求 Go Runtime 直接連 Shioaji read-only，尚缺 native Go Market Adapter，路徑會顯著變長。
4. 是否批准新增上述 `bounded_paper_evidence` release class，明確不取得 Canary／operational-ready，但不受完整三 Session QA 的前置要求？

在這四項決定確認前，可以完成離線 Module 實作與測試，但不能安全啟動第一筆 nonzero Paper。
