---
decision_id: execution-authorization-paper-lifecycle-20260724
created_at: 2026-07-24T16:13:56+08:00
owner: AI Hedge Fund Manager
status: approved
decision_type: execution_safety_control
---

# 採用 Risk Execution Authorization 與委託事件鏈

## 待決策事項

是否要求每筆 Paper／Simulation Execution 都先取得 Risk Tool 發行的短效、不可覆寫 Authorization，並以 Broker Event Chain 管理狀態與取消。

## 建議

採用。Execution Agent 不得直接組合 Broker 委託參數，只能執行 Authorization 中的精確 order。

## 證據

- Risk、Broker 與全平台測試分別為 13/13、27/27、73/73。
- test-only Paper 端到端流程完成：Risk 核准、授權、dry-run、submitted、cancelled、reconcile。
- Risk 檢查 22/22；Execution 對帳 5/5。
- 修改 Proposal、過期 Authorization、Risk 拒絕、不同 task/mode 與重複 client ID 均有拒絕測試。
- Simulation submit/cancel 經隔離 Mock 驗證只使用 `simulation=True`。
- 本次沒有登入券商或送出任何券商委託。

## 風險與替代方案

- Simulation 實際生命週期尚未使用永豐模擬環境做外部驗證。
- Simulation `execution-status` 目前只驗證本地事件鏈，不宣稱券商即時狀態。
- Simulation 對帳仍會標記 `external_state_verified: false`。
- 正式環境交易仍完全未實作。

## 批准後影響

- Paper 可由 Agent 依短效授權完成可稽核的 submit/status/cancel/reconcile。
- Simulation 具備相同 CLI 契約，但實際送出前仍須任務 Context 與明確確認。
- Live 不會取得 Execution Authorization。

## 人類決定

使用者指示「繼續」，批准建立此安全流程；未批准正式交易。
