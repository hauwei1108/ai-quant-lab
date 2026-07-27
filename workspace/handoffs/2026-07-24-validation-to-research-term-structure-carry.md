---
handoff_id: validation-to-research-tx-term-structure-carry-0.1.0
task_id: backtest-validate-term-structure-carry-2026-07-24
cycle_date: 2026-07-24
created_at: 2026-07-24T18:25:00+08:00
from_agent: Validation Agent
to_agent: Research Agent
status: completed
requires_human_approval: false
authorization: workspace/decisions/2026-07-24-next-strategy-research-mandate.md
---

# 0.1.0 完整性拒絕與後續研究

## 決策

`tx-term-structure-carry 0.1.0` 為 `rejected`。

這不是報酬門檻失敗，而是換月治理無法保證持有腿在到期日前退出。Candidate 禁止補值或替換契約，因此 Validation 在首次完整性錯誤即短路。

## 證據

- Failed Run：`workspace/backtests/runs/bt-86d88d6c275719372f3e.json`
- Validation：`workspace/validation/results/val-d2851724c33340fa1a29.json`
- 報告：`reports/daily/2026-07-24/tx-term-structure-carry-0.1.0-validation-val-d2851724c33340fa1a29.md`

## 下一步

Research Mandate A 已要求處理契約到期。Research Agent 可建立全新 0.2.0：

- 先透過 Market CLI 取得版本化到期日／最後交易日證據。
- 事前規定在到期日前至少一個完整交易日退出。
- 保留 0.1.0 的拒絕結果，不得覆寫或稱為調參救回。

這仍屬同一個已批准的期限結構研究方向，不涉及 Paper、資金或交易，不需再次請示。
