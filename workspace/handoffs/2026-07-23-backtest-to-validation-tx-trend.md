---
handoff_id: backtest-to-validation-tx-trend-20260723
task_id: tx-trend-research-2026-07-23
cycle_date: 2026-07-23
created_at: 2026-07-23T23:05:58+08:00
from_agent: Backtest Agent
to_agent: Validation Agent
status: completed
requires_human_approval: false
---

# TX Trend Following 回測證據

## 使用的資料與 Tool

- Strategy：`tx-trend-following` 0.1.0
- 資料：FinMind TX 日盤，2025-01-02 至 2026-07-23
- 共同績效樣本：2025-05-22 至 2026-07-23，共 285 期
- 成本：單邊 2 點
- Tool：`backtest run`、`backtest compare`

## 結論與證據

| 參數 | Run | 總報酬 | Sharpe | 最大回撤 | 訊號切換 |
|---|---|---:|---:|---:|---:|
| 20/60 | `bt-9baff499d7d6aef85db2` | 114.21% | 2.76 | -11.92% | 2 |
| 10/50 | `bt-06b218b23c411942fc37` | 81.58% | 2.18 | -12.21% | 7 |
| 30/90 | `bt-eb216e3caa5531fc972c` | 104.59% | 2.59 | -11.92% | 2 |

同期間買入持有基準為 108.95%。三組皆為正，但只有 20/60 略高於基準；交易次數過少。

## 風險與假設

- 價格正規化報酬不是以保證金或帳戶權益計算的資金報酬。
- 主力契約換月可能包含不可交易跳動。
- 尚未執行 Out of Sample、Walk Forward、成本敏感度與參數過度擬合檢查。
- 最初三個不同暖機期 Run 不具可比性，已保留但排除於正式比較。

## 未完成事項

Strategy 階段只更新為 `backtested`，不是 `validated_candidate`，不得進入 Paper 或交易。

## 接收者下一步

Validation Agent 應預先固定樣本外切割、成本壓力與最低證據門檻後再執行驗證。
