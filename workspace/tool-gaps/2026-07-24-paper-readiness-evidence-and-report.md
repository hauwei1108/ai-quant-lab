---
tool_gap_id: paper-readiness-evidence-and-report-20260724
created_at: 2026-07-24T19:25:00+08:00
reported_by: Validation Agent
task_id: directional-carry-paper-readiness-2026-07-24
status: resolved
severity: lifecycle_safety
---

# Paper Readiness 帳戶、選擇偏誤與報告能力

## 原缺口

原 Backtest CLI 只保存價格正規化績效，無法以完整每日損益重建帳戶權益、保證金使用率、帳戶 Drawdown、PSR／DSR 與現金 Portfolio 邊際結果；Report CLI 也沒有 Readiness Artifact 的雜湊驗證與正式報告命令。

## 已完成契約

- Backtest Engine 1.10.0 保存 Directional Carry 完整 `period_log`。
- `backtest readiness` 驗證原 Validation 證據指紋與核心績效重現。
- Readiness 依事前固定 Plan 計算帳戶權益、保證金、PSR、DSR、家族試驗數及現金 Portfolio 邊際結果。
- Readiness 只輸出 `not_ready`、`needs_prospective_evidence` 或 `ready_for_paper_decision`，生命週期效果固定為 `none`。
- `report readiness` 驗證全部引用證據雜湊並產生不可覆寫報告。

## 不可採用的繞過方式

- 不把價格正規化報酬直接宣稱為帳戶報酬。
- 不因 DSR 失敗降低門檻或排除不利試驗。
- 不把異質策略、不同樣本窗與成本情境強行當成同分布獨立試驗。
- 不把 100 萬元研究情境當成批准資本。
- 不讓 Readiness 自動升級策略或呼叫 Risk／Broker。

## 驗證

- `tx-directional-carry 0.1.0` 已產生 `ready-dfe3cb4407ee8e6cdd27`。
- 核心績效與原 Validation 完全重現。
- 112 項工具測試通過。
- Repository Audit 947 項檢查零阻斷失敗；4 項為稽核啟用前已揭露的歷史缺口。
