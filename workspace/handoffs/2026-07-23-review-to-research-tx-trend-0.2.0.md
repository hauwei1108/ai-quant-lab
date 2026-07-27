---
handoff_id: review-to-research-tx-trend-020-20260723
task_id: tx-regime-strategy-library-research-2026-07-23
cycle_date: 2026-07-23
created_at: 2026-07-23T23:44:00+08:00
from_agent: Review Agent
to_agent: Research Agent
status: completed
requires_human_approval: false
---

# tx-trend-following 0.2.0 Reject 根因檢討

## 使用的資料與 Tool

- `backtest result --run bt-f0ae0fd79e15d260f419`
- `report validation --validation val-8348051ca26fcc2770c4 --cycle 2026-07-23`
- `strategy list`
- 資料截止：2026-07-23

## Tool 事實

- 四個歷史窗只有 2023–2026 通過；2011–2022 三個時間窗的報酬與 Sharpe 均失敗。
- 完整期間價格正規化報酬 -7.81%、Sharpe 0.03、最大回撤 -47.46%。
- 10/50、20/60、30/90 三組參數完整期間全部負報酬。
- 單邊成本 8 點時完整期間報酬 -20.32%。
- 完整期間切換 261 次、市場曝險 31.47%、現金 68.53%。
- Regime 分解中，`Bull|High` 約 +56.47%，`Bear|High` 約 -27.44%，`Bull|Normal` 約 -22.04%，`Bear|Normal` 約 +6.61%。
- 禁止與 uncertain Regime 曝險均為 0。

## Review Agent 判斷

1. **跨週期失效**：近期有效不能代表多市場循環有效。
2. **方向不對稱**：同一種趨勢規則不適合同時承擔所有 Bull 與 Bear Regime。
3. **Regime 邊界切換過密**：策略在方向、波動狀態切換時頻繁進出，交易成本敏感度惡化。
4. **績效集中**：主要正向證據集中在 `Bull|High`，不符合跨 Regime 穩健要求。
5. **績效口徑仍有限制**：期貨點數損益與價格正規化報酬不是完整帳戶資金報酬；此限制不能覆寫事前 Validation 的拒絕。

## 流程遵循

- Regime 規格、策略規則及門檻均在回測前固定。
- 沒有使用禁止或 uncertain Regime。
- Validation Reject 已由 Strategy CLI 正式記錄。
- 未進入 Portfolio、Risk、Broker、Paper 或 Live。

## 研究建議

不要修改 0.2.0。下一個研究題目應填補目前沒有策略覆蓋的 `Sideway × Low/Normal`，建立獨立 Mean Reversion Idea；其有效性必須由新的 Backtest 能力及完整 Validation 驗證。
