---
checkpoint_schema_version: 1
checkpoint_id: session-checkpoint-20260727-007
created_at: 2026-07-27T23:15:00+08:00
created_by: Governance Review Agent
status: completed
authority_effect: none
investment_decision: false
risk_approval: false
execution_authorization: false
supersedes:
  path: workspace/checkpoints/history/2026-07-27-session-checkpoint-006.md
  sha256: f40d0ea2055eb3fe8ed20c53365fb4431981587d7ca300daf1339e44bdf9a6f1
---

# AI Quant Lab Session Checkpoint 007

## 目前階段

TMF日盤與夜盤Experimental Paper作業線保持就緒。跨Session、隔夜及週末持倉的治理權已更正為活動Mandate 2.0.1原本的授權：由Agent依策略專屬證據、Context、Qualification、Risk與Broker Tool自主決定，不再列為逐策略人類批准事項。

## 本階段更正

- Decision：`workspace/decisions/2026-07-27-cross-session-agent-autonomy.md`
  - SHA-256：`dec68e14b53e8231f749bf95dd23fce10a1e325cf51a84379caa698efc65de8c`
- 固定點重掃：`workspace/decision-impact-scans/cross-session-agent-autonomy-20260727-final.yaml`
  - SHA-256：`8cd58f256d2c55dc646b32b6eae4d45eca22c8acbde8d8337ade0d14c317dd1f`
- 完成Run：`workspace/runs/2026-07-27-cross-session-agent-autonomy.yaml`
  - SHA-256：`413be76bc0cd4cf63c5468a9afabacfa74525136609ad9741807d79982e4ed1e`
- 活動Mandate 2.0.1未改版，因其早已明定隔夜與週末持倉為`allowed_by_strategy_and_risk`。
- Authority、Strategy Lifecycle、Portfolio／Validation Agent、Manage Portfolio／Run Investment Team Skill及Research Pipeline已同步。

## 目前夜盤行為不變

- `tmf-day-price-shock-night-reversal 0.1.0`沒有跨Session資格。
- 夜盤Context 1.0.0、Protocol、Execution Profile、Paper Broker Policy與五段Automation雜湊均未修改。
- 04:55仍開始強制平倉，05:00後部位必須為零。
- 若要跨Session，Research Agent須建立新策略版本並通過專屬資料、回測、跳空、成本、保證金、監控、Broker及Risk Gate。

## 待人類決策

- 第一次Live日期與實際入金。
- 提高20萬元帳戶的絕對風險上限。
- 新資產類別。
- 重大異常或最大回撤後重啟。

跨Session、隔夜或週末持倉本身不再是待人類決策；Agent在策略取得專屬資格後可自主決定。Live首次啟用仍需人類批准，但啟用後不需逐筆批准已取得資格的跨Session持倉。

## 下一步

2026-07-28 14:15照既定夜盤Automation開始第一個完整Experimental Paper週期。未來若Research Agent提出跨Session Candidate，依完整生命週期驗證，不需要為了使用授權而強制產生策略或交易。

## 不變的安全邊界

- Risk Tool拒絕不可覆寫，Broker Tool是唯一執行出口。
- 全帳戶目前最多一口TMF，正常計畫損失3,000元、絕對上限4,000元。
- 未驗證策略不得借用其他策略的跨Session資格。
- Live、真實資金及正式券商委託仍維持關閉。
- 本Checkpoint只作導航，不授予投資、Risk、Execution或Live權限。

