---
tool_gap_id: backtest-failed-run-validation-20260724
created_at: 2026-07-24T18:16:00+08:00
reported_by: Backtest Agent
task_id: backtest-validate-term-structure-carry-2026-07-24
status: resolved
severity: blocking
resolved_at: 2026-07-24T18:19:00+08:00
---

# 完整性失敗無法形成正式 Validation 證據鏈

## 已確認失敗

`tx-term-structure-carry 0.1.0` 基準回測在 2012-02-15 評價 `201202/201203` 時，near leg `201202` 缺少有效結算價；當日可用結算契約為 `201203`、`201206`、`201209`、`201212`。

Candidate 已規定持有腿缺價不得補值或替換，且屬完整性硬失敗。

## 現有 CLI 缺口

Backtest CLI 只回傳錯誤，不保存失敗 Run；`backtest validate` 只接受成功 Run，因此 Validation Agent 無法透過正式 CLI 產生 `rejected` 決策。

## 必要能力

- `backtest run` 遇到策略完整性硬失敗時，保存包含策略、Config、資料、Regime 雜湊與錯誤 details 的不可變 failed Run。
- 命令仍使用非零 Exit Code，且不得產生績效。
- `backtest validate` 接受 failed Run，確認 Plan 的策略／版本後直接產生 `integrity` gate 的 `rejected` Decision。
- 不要求或執行 Walk Forward、參數、成本 Run，因完整性硬失敗已足以拒絕。

## 解決結果

- Backtest Engine 1.7.1 會對已分類的完整性硬失敗建立不可變 failed Run，保留全部輸入雜湊與錯誤 details。
- failed Run 的 `result`／`metrics` 為空，命令仍回傳非零 Exit Code。
- Validation CLI 會比對 Plan、策略與 Regime 後，以 `integrity` gate 直接輸出 `rejected`，並列明未執行的 Walk Forward、參數與成本群組。
- Backtest 測試 34/34 通過。
