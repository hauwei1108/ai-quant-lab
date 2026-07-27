---
handoff_id: research-to-backtest-tx-term-structure-carry-0.1.0
task_id: research-tx-term-structure-carry-2026-07-24
cycle_date: 2026-07-24
created_at: 2026-07-24T18:03:00+08:00
from_agent: Research Agent
to_agent: Backtest Agent
status: validation_rejected
requires_human_approval: false
authorization: workspace/decisions/2026-07-24-next-strategy-research-mandate.md
---

# 交付 TX 期限結構／Carry Idea

## 結論

`tx-term-structure-carry 0.1.0` 已事前固定為跨確定 Regime 的相對價值 `return_seeking` Idea。它以近次月 Calendar Spread 測試曲線極值收斂，不預測台指方向。

## 已完成

- Market CLI 期限結構能力與 12/12 離線測試。
- 4,056 日正式曲線覆蓋及流動性品質證據。
- 假設、兩腿定義、滾動分位、流動性、換月、Regime、成本、有限參數空間及失敗條件。
- Candidate：`workspace/candidates/tx-term-structure-carry-0.1.0.yaml`。
- Strategy Register Run ID：`d49747cdab3346ecbcc9159f8c2a49c0`。
- Strategy Library SHA-256：`3babbe6042d3f0977d0e24026b2db0335966bc7624dcbc788a96e972ee71dd23`。
- 研究報告：`reports/research/2026-07-24-tx-term-structure-carry-idea.md`。

## 邊界

- 尚未執行任何回測或查看策略績效。
- Backtest CLI 1.6.0 不支援 Calendar Spread；Tool Gap 位於 `workspace/tool-gaps/2026-07-24-backtest-term-structure-carry.md`。
- 人類選擇 A 已授權 Tool Gap、回測與 Validation，因此平台可直接補齊能力；不需要再次詢問「是否繼續」。
- Paper、資金、Risk、Broker 與任何委託仍未獲批准。

## Tool Gap 解決

Backtest Engine 1.7.0 已通過 32/32 測試並正式宣告支援 `tx-term-structure-carry`。Backtest Agent 現可建立事前固定 Config／Validation Plan 並執行，不需再次請示。

## 最終結果

- Failed Run：`bt-86d88d6c275719372f3e`
- Validation：`val-d2851724c33340fa1a29`
- 決策：`rejected`
- Gate：`integrity`
- 原因：2012-02-15 評價時，持有的 near leg `201202` 已無有效結算價。

0.1.0 stage 保持 `idea`，Portfolio eligibility 為 false；Walk Forward、參數與成本群組未執行，也沒有績效可解讀。
