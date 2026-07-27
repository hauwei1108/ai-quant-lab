---
handoff_id: governance-to-experimental-paper-operations-20260725
created_at: 2026-07-25T10:20:00+08:00
from:
  - Validation Agent
  - Portfolio Agent
to:
  - Market Agent
  - Strategy Agent
  - Portfolio Agent
  - Risk Agent
  - Execution Agent
  - Review Agent
status: ready_for_next_eligible_trading_day
---

# Experimental Paper 營運交接

## 活動授權

- Context：`workspace/context/experimental-paper-tmf-intraday.yaml`
- Protocol：`workspace/observations/protocols/tmf-prior-day-carry-intraday-0.1.0-experimental-paper-v2.yaml`
- 策略：`tmf-prior-day-carry-intraday 0.1.0`
- 模式：僅本地 Paper
- 真實資金與 Live：禁止

## 執行順序

盤前依序執行 Market Evidence、Market Agent Regime、Paper Signal、Portfolio 決策、Paper Snapshot、Risk Decision、Execution Authorization及本地 Paper Submit。任一 Gate 不通過即持有現金。

盤後依序執行：

1. `paper-settle`
2. `paper-monitor-stops`
3. `paper-close-eod`
4. `paper-snapshot`
5. `risk monitor`
6. `execution-reconcile`
7. Review、Audit、Alert 與 Live Evidence Sufficiency

## 不可變界線

- 單筆與總部位最多一口。
- 正常預定損失目標 3,000 元，硬上限 4,000 元。
- 收盤後部位必須為零。
- Risk 拒絕不可覆寫。
- 不得登入永豐正式環境或 Simulation，不得啟用 CA。
- Gmail 未有 Connector 送達回執前，只能記錄 Outbox，不能宣稱已寄出。

