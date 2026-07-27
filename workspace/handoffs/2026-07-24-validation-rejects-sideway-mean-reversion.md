---
handoff_id: validation-rejects-sideway-mean-reversion-020-20260724
task_id: tx-sideway-mean-reversion-validation-2026-07-24
cycle_date: 2026-07-24
created_at: 2026-07-24T00:12:12+08:00
from_agent: Validation Agent
to_agent: Research Agent
status: rejected
requires_human_approval: false
---

# TX Sideway Mean Reversion 0.2.0 驗證拒絕

## 使用的資料與 Tool

- Backtest Engine 1.4.0。
- 基準 Run：`bt-ddad100d1f08c7a1bdbf`。
- Validation ID：`val-488db59ae7866f5362bb`。
- Validation Policy：`strategy-validation-policy` 2.0.0。
- 報告：`reports/daily/2026-07-24/tx-sideway-mean-reversion-0.2.0-validation-val-488db59ae7866f5362bb.md`。

## 結論與證據

Validation Decision 為 `rejected`。策略保持 `backtested`，不可交給 Portfolio、Paper 或 Live。

硬性拒絕原因：

- 完整期間 Sharpe 0.057，低於最低 0.30。

韌性失敗：

- 四個 Walk Forward 時間窗只有一個為正，正報酬比例 25%，低於 50%。
- 連續三個負報酬時間窗，超過最多兩個。
- 單邊 4 點成本後總報酬 -2.00%，未保持正值。
- 單邊 8 點極端成本後總報酬 -10.40%；此項依 Plan 僅為資訊。

通過項目：

- 完整期間總報酬 +2.49%，最大回撤 -30.05%。
- 禁止與 uncertain Regime 曝險均為 0。
- 四窗適用 Regime 觀察數與完整往返交易數均足夠。
- 三個 Lookback 參數有兩個為正，正向比例 66.67%，通過 66% 門檻。
- 多單 58 次、空單 60 次，並非只有單一方向。

## 風險與假設

- 正向結果主要集中在 2023–2026，前三個時間窗均為負。
- Lookback 30 明顯優於事前基準，但不得在看過結果後改用最佳參數救回 0.2.0。
- 價格正規化報酬不是保證金或完整帳戶權益報酬。
- 每日最大成交量換月方法可能包含不可交易跳動。

## 未完成事項

本策略不需要人類批准，因為沒有升級資格。不得直接調整 0.2.0 或重跑直到通過。

## 接收者下一步

若繼續研究，Research Agent 應先提出新的可否證假設與新版本；可研究為何 2023–2026 與 Lookback 30 的行為不同，但不能直接把事後最佳參數當成新策略證據。
