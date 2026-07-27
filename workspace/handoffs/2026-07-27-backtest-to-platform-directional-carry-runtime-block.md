---
handoff_id: backtest-to-platform-directional-carry-runtime-block-20260727
task_id: tx-directional-carry-shadow
cycle_date: 2026-07-27
created_at: 2026-07-27T19:04:00+08:00
from_agent: Backtest Agent
to_agent: Governance Review Agent
status: completed
requires_human_approval: false
---

# Directional Carry Shadow Runtime Gate交接

## 使用的資料與Tool

- Protocol 0.1.0 v6與0.2.1 v2要求Backtest Engine 1.16.0、Runtime及Golden Tests固定雜湊。
- 實際Backtest Tool為1.18.0；`backtest health`正常，但共用Runtime及Golden Tests雜湊已改變。
- Cost Observation：`workspace/cost/observations/2026-07-27/tx-directional-carry-shadow.yaml`。
- Incident：`workspace/incidents/tx-directional-carry-shadow-runtime-contract-mismatch-20260727.yaml`。

## 結論與證據

本輪在確定性Runtime Gate停止，沒有執行Strategy Signal或Backtest，也沒有Market外部同步、Portfolio、Risk、Broker、Paper或Live操作。這不是Directional Carry績效或策略失敗。

## 風險與假設

共用檔案雜湊會因無關Engine新增而中斷Shadow；另一方面Confirmed Reversion沒有等價Runtime Gate。兩者必須改用Engine-specific Fingerprint。

## 未完成事項

- 建立Fingerprint CLI契約與實作。
- 使用2026-07-24前資料驗證Backtest 1.18重現性。
- 建立新版Protocol與每週批次Automation。

## 接收者下一步

修復已完成：

- `backtest fingerprint --engine tx-directional-carry` 已實作並通過測試。
- 使用 2026-07-23 以前資料重跑 0.1.0 與 0.2.1，所有策略結果欄位完全一致。
- 新 Protocol v7／v3 已改綁 Engine Fingerprint，prospective_start 維持 2026-07-24。
- 遺漏的前瞻觀察已補跑，兩版本皆因到期安全規則維持現金。
- Automation 已恢復，改為台北時間每週五 19:15 批次執行。
- Observation 狀態已改為 `workspace/observations/states/` 的不可變 `supersedes` 鏈，避免正常更新破壞歷史 Memory Index。

後續由 Backtest Agent 依新 Protocol 持續觀察；本交接無待處理阻擋。
