# Portfolio CLI

Portfolio CLI 封存 Portfolio Agent 已完成的決策，不選策略、不判斷 Market Regime、不配置資金、不做風控，也不下單。

```text
portfolio health
portfolio record --decision <agent-decision.yaml> --context <task-context.yaml> [--dry-run]
portfolio align --decision <agent-alignment.yaml> --context <task-context.yaml> [--dry-run]
```

`record` 驗證：

- 決策的 task、mode、product 與 Context 一致。
- Market Agent Regime Artifact 的日期、商品、分類、信心及 SHA-256 正確。
- 引用的 Signal Artifact 不可變且日期、商品一致。
- `cash` 決策沒有委託，且包含原因與重新評估條件。
- `orders` 決策只能使用 `portfolio_eligible=true`、非 `flat` 且用途相符的 Signal。
- 每筆委託方向必須與所引用 Signal 一致，並包含契約、開平倉、口數、委託方式、估計保證金與失效條件。
- Schema v2 可把 `signal_product` 與執行 `product` 分離；跨商品時必須引用 SHA-256 完全相符的 Execution Profile，且本次 Context 的 `approved_execution_profiles` 必須有人類明確列入該 Profile ID／版本。
- Schema v2 的每筆開倉另須包含正數 `planned_loss_twd` 與方向正確的 `protective_stop_price`；Portfolio Tool 只驗證聲明完整，實際上限仍由 Risk Tool 不可覆寫地判定。
- 只有當 Context 同時要求當日平倉，且被選中的相同策略 ID／版本明確要求日終歸零時，開倉 Proposal 才會封裝 `risk_qualification.overnight_position: false` 與 `weekend_position: false`。未能完整證明、跨 Session 或可隔夜的情況一律不代填，交由 Risk Tool 失敗關閉。
- 夜盤Context只有在單一`night` Session、Context與精確策略都要求05:00前歸零、05:00後及週末
  禁止持倉時，才可產生相同的false資格；營運Workflow可依已批准的安全層提早於04:45停止新風險、
  04:50開始歸零，這不放寬策略持倉資格。跨越曆日午夜本身不等於跨Session持倉。
- 每筆Risk Proposal保存與Portfolio決策完全相同的`as_of`交易日，供Risk Tool綁定同週期Automation Gate；不得用建立時間或目前曆日猜測交易週期。
- Schema v2 可在 Signal 轉為 `flat` 或反向時提出 `Close`；平倉方向與口數必須由 Broker Snapshot 的實際持倉驗證，不能同時反手，也不要求新的停損欄位。
- Research 模式、禁止建立投資提案的 Context、未批准的 Live Context 一律不得產生委託。

非 dry-run 會建立：

- Portfolio Artifact：`workspace/portfolio/decisions/<as-of>/<portfolio_id>.json`
- 每筆待 Risk 評估的 Proposal：`workspace/risk/proposals/<proposal_id>.json`

所有產物不可覆寫。Risk Proposal 固定標記尚未核准；必須另外通過 `risk evaluate`，Portfolio CLI 的成功不等於 Risk Approval 或 Execution Authorization。

`align`用於多策略決策的證據對齊，不替Agent選策略，也不產生Risk Proposal或委託：

- 至少引用兩個不可變Signal Artifact，逐一驗證SHA-256、日期、商品與方向。
- 每個Signal必須有且只有一筆Agent配置，明確標示`selected`、`excluded`或`cash`、資本權重、預定風險與目標口數。
- 每個商品須引用同日Market Agent Regime Artifact，並驗證最終判斷者。
- 同商品出現相反非flat訊號時，Agent必須明確聲明衝突；結果只能全部現金，或只選擇其中一個Signal。
- 配置後總預定風險與總口數不得超過Context上限。
- `research_rehearsal`可驗證尚未具Paper資格的Signal，但不得產生交易；`paper_planning`只接受具Paper資格的Signal。
- 非dry-run只建立`workspace/portfolio/alignments/<as-of>/<alignment_id>.json`不可變證據。

Exit Code：

| Code | 意義 |
|---|---|
| 0 | 驗證及封存成功 |
| 2 | 輸入或 Context 無效 |
| 3 | YAML 能力不可用 |
| 4 | 證據、雜湊、Regime 或 Signal 無效 |
| 5 | 權限或生命週期不允許 |
| 7 | 不可變產物衝突 |
| 6 | 未預期錯誤 |
