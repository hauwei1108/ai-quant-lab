---
handoff_id: backtest-to-validation-tmf-multi-strategy-20260727
task_id: autonomous-strategy-research
cycle_date: 2026-07-27
created_at: 2026-07-27T12:10:34+08:00
from_agent: Backtest Agent
to_agent: Validation Agent
status: exploratory_evidence_ready
requires_human_approval: false
---

# TMF多策略探索回測交接

## 使用的資料與 Tool

- Context：`workspace/context/autonomous-research-operations.yaml`，SHA-256 `6d441497b93fe24b92965209aad2484a7929d8afa75f07b1664f4496d4568ebd`。
- Validation Policy：`rules/validation-policy-2.1.0.yaml`，SHA-256 `b2a0d1b43a5d1af1d9df681110eb4ef69f65d58975143743932bdee57ca31d98`。
- 市場資料期間：2024-07-29至2026-07-24；評估期間：2025-01-02至2026-07-24。
- 所有結果均由`strategy`與`backtest` CLI產生；沒有呼叫Portfolio、Risk或Broker。

## High-Volatility Breakout

- Strategy：`tmf-high-volatility-breakout 0.1.0`。
- Baseline Run：`bt-22a3826a1e56accae6de`。
- Artifact：`workspace/backtests/runs/bt-22a3826a1e56accae6de.json`，SHA-256 `ea6d7760b890adf5a9ce3be8ac240c1aafea0e5c103829166fd02c07b864ed4c`。
- 總報酬約-5.87%、Sharpe -0.297、最大回撤約-15.69%。
- 完整往返6筆，全部為多單；空單0筆，勝率16.67%，失敗突破率83.33%。
- 禁止與uncertain Regime曝險均為0。
- Baseline已同時觸發負總報酬、Sharpe低於0.30及缺少空方事件三項事前失敗條件。

## Sideway Confirmed Reversion

- Strategy：`tmf-sideway-confirmed-reversion 0.1.0`。
- Baseline Run：`bt-5cb938179f40a057f2d3`。
- Artifact：`workspace/backtests/runs/bt-5cb938179f40a057f2d3.json`，SHA-256 `46677d10380b0450a466bb7e8afca49a960c0fbffcab9a84f9e72a20b5c14317`。
- 評估期375筆觀察中，`Sideway × Low/Normal`適用Regime觀察數為0。
- armed事件、確認進場及完整往返均為0，Sharpe無法計算，現金比率100%。
- 禁止與uncertain Regime曝險均為0。

## 事前順序與短路

- 評估Plan先檢查整體報酬與Regime覆蓋，再做參數鄰域及成本壓力。
- Breakout在Baseline已無整體優勢；成本提高只會降低結果，參數搜尋會形成事後挑選，因此未執行變體。
- Confirmed Reversion沒有任何適用Regime；參數與成本變體不能創造適用觀察，因此未執行變體。
- 未呼叫`backtest validate`，因本輪資料已被研究團隊查看，Plan明定`historical_validation_allowed: false`。

## Validation邊界

- 只能判定探索可行性，不得產生`validated_candidate`、Paper或Live資格。
- `backtested`只代表已有回測證據，不代表投資組合可用。

