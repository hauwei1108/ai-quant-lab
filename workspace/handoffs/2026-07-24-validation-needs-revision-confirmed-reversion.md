---
handoff_id: validation-needs-revision-confirmed-reversion-20260724
task_id: tx-confirmed-reversion-validation-2026-07-24
cycle_date: 2026-07-24
created_at: 2026-07-24T00:42:48+08:00
from_agent: Validation Agent
to_agent: Research Agent and Review Agent
status: needs_revision
requires_human_approval: false
---

# TX Sideway 反轉確認均值回歸驗證退回

## 使用的資料與 Tool

- Backtest Engine 1.5.0。
- 基準 Run：`bt-aa7b497a7c5aa6faedc8`。
- Validation ID：`val-e5f4a1f841bd1d06fd83`。
- Validation Policy：`strategy-validation-policy` 2.0.0。
- 報告：`reports/daily/2026-07-24/tx-sideway-confirmed-reversion-0.1.0-validation-val-e5f4a1f841bd1d06fd83.md`。

## 結論與證據

Validation Decision 為 `needs_revision`。策略保持 `backtested`，不可交給 Portfolio、Paper 或 Live。

通過項目：

- 完整期間總報酬 +13.55%、Sharpe 0.366、最大回撤 -8.01%。
- 四個 Walk Forward 有三個為正，正報酬比例 75%，連續負窗最多一個。
- 八個事前參數版本全數為正。
- 單邊 4 點成本後 +12.37%，8 點極端成本後 +10.04%。
- 禁止與 uncertain Regime 曝險均為 0。
- 多單 15 次、空單 12 次。
- armed、確認、取消與退出證據完整。

未通過項目：

- 四個 Walk Forward 的完整往返為 9、9、6、3，全部低於每窗最低 10。

## 風險與假設

- 優勢看起來改善，但有效交易事件太少，尚不足以證明跨期可重複性。
- 歷史資料已用於提出此 Idea，不是完全未見資料。
- 不得把最低活動門檻從 10 下調，也不得只改用事件較多的參數版本。

## 未完成事項

尚缺足夠的獨立交易事件與 2026-07-24 之後的前瞻資料。

## 接收者下一步

優先累積新的前瞻資料並維持策略凍結。若 Research Agent 改變訊號以增加交易數，必須建立新 Candidate，承認這是新假設並重新走完整生命週期；不得修改 0.1.0。
