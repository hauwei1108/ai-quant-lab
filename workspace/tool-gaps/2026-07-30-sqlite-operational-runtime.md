---
gap_id: sqlite-operational-runtime-20260730
created_at: 2026-07-30T21:25:00+08:00
reported_by: Governance Agent
workflow: workspace/plans/sqlite-operational-runtime-1.0.0.yaml
step: 建立可凍結、可恢復及可驗證的Agent營運控制面
status: approved_implementation_pending
severity: blocking_paper_new_risk
---

# SQLite營運Runtime、可執行Preflight與Frozen Release缺口

## 缺少的能力

目前Repository尚未具備以下完整能力：

- 只可經`ops` CLI存取的SQLite Runtime Store；
- Release、Cycle、Schedule Claim、Lease、Heartbeat、Terminal與Dependency狀態機；
- Transactional Outbox、不可變Runtime Event匯出、驗證及重建；
- 逐Scenario執行實際Automation Prompt與CLI的虛擬時間Replay；
- 拒絕同一Cycle混用不同Release的Readiness及Audit；
- 只執行`ops schedule watchdog`、沒有交易權限的Windows Task Scheduler設定；
- 同一Frozen RC連續三個完整日夜盤交易日的Canary證據。

## 為何阻塞

現有檔案式Ledger、Readiness與Preflight可以保存證據，但無法單獨提供原子Claim、Crash Recovery、
單一Release一致性及Scenario專屬可執行證明。若在缺口尚未補齊時繼續允許新Paper風險，
仍可能重現漏跑、重複執行、混用契約或文字宣告成功但實際路徑未完成的問題。

## 已採取的安全措施

- 日盤盤前、夜盤盤前及夜盤進場狀態閘門均已設為`PAUSED`。
- 日夜盤狀態核對、強制歸零、05:00零曝險及盤後檢討能力均保留。
- Live、正式帳務、Simulation、CA與正式委託維持關閉。

## 不可採用的繞過方式

- Agent不得直接下SQL或以SQLite取代投資判斷、Risk或Broker Tool。
- 不得用共享的概括性`passed`檔案冒充逐Scenario執行證據。
- 不得把不同Release產生的日盤、夜盤或跨午夜結果拼成同一Canary週期。
- Windows Task Scheduler不得啟動投資Agent、呼叫Risk／Broker、存取秘密或建立新風險。
- 不得補造、改寫或重新標示既有失敗與Legacy Evidence。

## 核准修復順序

依`workspace/plans/sqlite-operational-runtime-1.0.0.yaml`執行Phase 1至Phase 5。只有完成Rules、
Skills、`ops` CLI、SQLite Migration、可執行Replay、Watchdog權限驗證、Operational Preflight
及Frozen RC後，才可重新評估恢復新Paper風險；完成Canary只授予`operational_ready`，
不授予Live。
