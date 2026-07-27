---
decision_id: shadow-runtime-fingerprint-weekly-cadence-20260727
created_at: 2026-07-27T19:02:00+08:00
owner: AI Hedge Fund Manager
status: completed
decision_type: shadow_research_runtime_and_cadence
impact_scan_status: completed
unresolved_items: 0
---

# TX Shadow Runtime Fingerprint與每週批次修復

## 人類決定

AI Hedge Fund Manager於2026-07-27指示「那就開始做吧」，批准處理本日前瞻Shadow發現的Runtime雜湊、失敗紀錄、Protocol一致性與每日低價值排程問題。

## 決定

- Directional Carry Shadow先暫停，修復及驗證完成前不重複執行。
- 建立Engine-specific Fingerprint，取代整個Backtest實作檔與全部測試檔的粗粒度Runtime Gate。
- 使用2026-07-24前的固定資料驗證Engine 1.18對Directional Carry及Confirmed Reversion的重現性；不得使用2026-07-27結果修改策略、參數或門檻。
- 相容時建立新版Protocol並保留原前瞻起點；不相容時必須新建策略或Runtime版本及新前瞻起點。
- Confirmed Reversion及Directional Carry都改為每週五盤後批次；252日／10筆門檻不變，但只作長期Shadow重新驗證條件，不是TMF Paper或第一次Live前置條件。

## 不變邊界

- Shadow仍是read-only research，Portfolio、Risk、Broker、Paper、Simulation及Live全部禁止。
- TMF雙策略Experimental Paper及其Automation不變。
- 凍結策略、Config、歷史Validation、Readiness與生命週期不得覆寫。

## 決策影響掃描

- 初次掃描：`workspace/decision-impact-scans/shadow-runtime-fingerprint-weekly-cadence-20260727-initial.yaml`
- 完成掃描：`workspace/decision-impact-scans/shadow-runtime-fingerprint-weekly-cadence-20260727-final.yaml`
- 完成掃描 SHA-256：`2bc6ff872d6b1c9ec110d203d0b76ab398042399bb2a58f82f727a14cdf3a79d`
- 需同步：Incident、Run、Handoff、Observation、Backtest CLI／Tool／Tests、Workflow、Protocol、Registry、Automation、雜湊與Audit。
- 未處理項目：0。

## 完成結果

- `tx-directional-carry` Engine Fingerprint：`eaa917c9e48a76c288dccd0504671c4ee863d418b7a0c4a2c696bffd7af9466d`。
- `tx-sideway-confirmed-reversion` Engine Fingerprint：`aa10950c5d727c8004189724ec168778579364620322f08badb91ce238b7c15d`。
- 三個策略版本使用 2026-07-23 以前資料在 Engine 1.18.0 逐欄完全重現，前瞻起點不需重設。
- Directional Carry 遺漏觀察已補跑；兩版本均為 1 個完整交易日、0 筆往返、全現金。
- 兩個 Shadow Automation 已啟用，台北時間每週五 19:15 批次處理全部未見完整交易日。
- Observation 狀態改採不可變 `supersedes` 鏈，歷史 Memory Index 完整性已恢復。
- 212 項測試通過；最終 Audit 1,209 項檢查、0 個新失敗。

## 決策效果

- 不修改任何策略、參數、Validation、Readiness、風控、資金或交易權限。
- 不影響目前 TMF Experimental Paper。
- Shadow 門檻仍可累積長期證據，但不是目前 Paper 或第一次 Live 的阻擋條件。
