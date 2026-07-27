---
decision_id: tmf-multi-strategy-experimental-paper-activation-20260727
created_at: 2026-07-27T14:12:00+08:00
owner: Validation Agent_and_Portfolio Agent
status: approved
decision_type: experimental_paper_portfolio_activation
impact_scan_status: completed
unresolved_items: 0
supersedes:
  path: workspace/decisions/2026-07-27-tmf-multi-strategy-experimental-paper-operations.md
  sha256: 9cc8c72a28f775c730cecf61a3d13712cfe882860288d7fa6e952ab599e164d5
  prior_status: approved_pending_propagation
---

# TMF 雙策略 Experimental Paper 最終啟用決策

## 決定

自 2026-07-28 的下一個完整交易週期起，Portfolio Agent 每日共同評估：

- `tmf-prior-day-carry-intraday` 0.1.0
- `tmf-prior-day-price-shock-intraday-reversal` 0.1.0

固定採 `agreement_then_cash`：

1. 只有一個合格非 `flat` 訊號時，選該策略。
2. 兩個同向時，選 Carry。
3. 兩個反向時，持有現金。
4. 兩者 `flat` 或任一必要證據無法驗證時，持有現金。
5. 禁止依當日或歷史實現損益事後挑選。

任何時間最多選一個策略、全帳戶最多一口、總預定損失絕對上限 4,000 元。
所有正常開倉仍須通過 Risk Tool 與短效 Execution Authorization。

## 生效證據

- Context：`workspace/context/experimental-paper-tmf-intraday-1.4.0.yaml`
  - SHA-256：`9cd68c6c843cedaa99d6691af74bcdc0d5e6bfa20396d7082249a1cf76d93cfa`
- Context Mirror：`workspace/context/current-task.yaml`
  - SHA-256：`9cd68c6c843cedaa99d6691af74bcdc0d5e6bfa20396d7082249a1cf76d93cfa`
- Active Selector：`workspace/context/active-task.yaml`
  - SHA-256：`ed369897efffe0e759a26b66ba0fa74e1e7c738a7073d6914d673efc516483ed`
- 最終 Protocol：`workspace/observations/protocols/tmf-multi-strategy-intraday-experimental-paper-v2.yaml`
  - SHA-256：`854c7137a3438960ca9aa65ce4ae0e500baf5d468d7eecbca3e49139449e45c5`
- 歷史組合比較：`workspace/validation/portfolio-comparisons/portfolio-comparison-b9db1c70e9986f992a17.json`
  - SHA-256：`f6251cb3db2cddc1f5b6d69ed973851481decb73b60758bd0c03536a947e70d2`

## 已同步項目

- Context、Selector 與 Mirror。
- 雙策略 Protocol、Observation、Validation Report、Run 與 Handoff。
- 盤前、盤中狀態閘門、五分鐘曝險監控與盤後四個 Automation Prompt。
- Portfolio CLI 多策略對齊契約。
- 203 項 Tool 測試、Repository Audit 與 Memory Audit。

## 不變的邊界

- 不提高 20 萬元資金或任何絕對風險上限。
- 不允許同時持有兩個策略或超過一口。
- Risk Tool 拒絕不可覆寫，Broker Tool 仍是唯一執行出口。
- 2026-07-27 不補做盤前決定或新增風險。
- Paper 不登入正式券商帳戶、不送正式委託、不使用真實資金。
- 第一次 Live 與實際入金仍需人類明確批准。

## 決策影響掃描

- 最終掃描：`workspace/decision-impact-scans/tmf-multi-strategy-experimental-paper-activation-20260727.yaml`
- 未處理項目：0。

