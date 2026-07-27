---
handoff_id: research-to-backtest-tx-term-structure-carry-0.2.0
task_id: research-tx-term-structure-carry-0.2.0-2026-07-24
cycle_date: 2026-07-24
created_at: 2026-07-24T18:29:00+08:00
from_agent: Research Agent
to_agent: Backtest Agent
status: blocked_by_tool_gap
requires_human_approval: false
authorization: workspace/decisions/2026-07-24-next-strategy-research-mandate.md
---

# 交付到期安全 0.2.0

0.2.0 只針對 0.1.0 的到期完整性失敗建立新版本：

- 固定使用 `taifex-tx-monthly-contract 1.0.0`。
- 距 near 最後交易日小於等於 1 個交易日時退出且禁止進場。
- 到期安全距離 `[1, 2, 3]` 納入事前單因子穩定性。
- 0.1.0 的 rejected Decision、failed Run 與報告維持不可變。

Backtest Tool Gap：`workspace/tool-gaps/2026-07-24-backtest-expiry-safe-carry.md`。

Strategy Register Run ID：`a5cae5dc0a3147c7ad7b85dcedef2f8d`；Library SHA-256：`e7c3c2176a8c5669fe5a15f779bf771dc3f4d41bc291f4a6cd0d1df387df5c4b`。

Mandate A 已授權 Tool Gap、回測與 Validation；Platform 可直接補齊，不需再次請示。Paper、資金、Risk、Broker 與委託仍未授權。
