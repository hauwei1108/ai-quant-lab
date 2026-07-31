---
handoff_id: backtest-to-governance-tx-confirmed-reversion-shadow-policy-selector-mismatch-20260731
task_id: tx-confirmed-reversion-shadow
cycle_date: 2026-07-31
created_at: 2026-07-31T19:16:47+08:00
from_agent: Backtest Agent
to_agent: AI Hedge Fund Manager
status: blocked
requires_human_approval: true
---

# 交接主旨

TX Confirmed Reversion 前瞻 Shadow因活動Policy Selector與任務固定版本不一致而停止。

## 使用的資料與 Tool

- 讀取明確Shadow Context、Observation基準、最新可驗證State與凍結Protocol。
- 以本機SHA-256驗證策略、Config、State、Protocol及政策Selector；未呼叫Market、Strategy或Backtest CLI。
- Report CLI的首次成本命令輸入錯誤Observation類型而被拒絕，沒有產生投資或交易Artifact；後續正確成本Observation另行封存。

## 結論與證據

- 任務固定要求為Model Routing 1.3.0與AI Cost 1.1.0；活動Selector實際分別為1.4.0與1.2.0。
- 目前1.4.0仍含`confirmed_reversion_shadow: gpt-5.6-terra/medium`，但不能據此忽略版本不同。
- 已在Market同步、Fingerprint與Backtest前fail-closed；Observation State、凍結策略、固定Config、Protocol與既有`needs_revision` Validation均未變更。
- Incident：`workspace/incidents/tx-confirmed-reversion-shadow-policy-selector-mismatch-20260731.yaml`。
- 停止Run：`workspace/runs/2026-07-31-tx-confirmed-reversion-shadow-policy-selector-mismatch.yaml`。
- AI Cost Report：`reports/cost/2026-07-31/ai-cost-16be69f022d56f434d7f.json`；Provider Usage不可驗證，Token與金額均為`null`。

## 風險與假設

- 若不先完成新版本Policy的明確綁定與影響掃描，執行會混用歷史固定政策與活動治理。
- 本任務為TX日盤研究觀察；它不變更已確認TMF Paper Operating Scope，也不就夜盤或跨午夜Coverage作任何完整性結論。

## 未完成事項

- 重新綁定本Automation至現行1.4.0／1.2.0，或由人類恢復指定1.3.0／1.1.0。
- 決策完成後，重新驗證Automation Definition／雜湊，才可重啟自上次成功Observation後的所有完整交易日批次。

## 接收者下一步

確認本Automation應使用的版本化Model Routing與AI Cost Policy，並核准對應的治理同步。
