---
decision_id: tmf-experimental-paper-premarket-cash-20260727
created_at: 2026-07-27T08:24:46+08:00
owner: Portfolio Agent
status: approved
decision_type: routine_paper_portfolio_cash
impact_scan_status: completed
unresolved_items: 0
---

# 2026-07-27 TMF Experimental Paper盤前現金決定

## 建議

本次維持Paper帳戶全現金，不建立TMF開倉委託。

## 證據

- 活動Context 1.3.0與Protocol 5.0.0雜湊相符。
- Market Agent：2026-07-24完整日盤為`Bull × High`，信心0.95。
- Strategy CLI：策略為`experimental_paper`、`portfolio_eligible=true`，但有效Signal為`flat`。
- Paper Snapshot：權益與可用保證金均200,000元，持倉0口，`production_accessed=false`。
- Portfolio CLI：`cash`，0筆Risk Proposal。

## 風險與替代方案

- 高波動Regime可能快速改變，但沒有非flat合格Signal時不能建立方向性風險。
- 不採用MKT追求成交，也不臨時改限價、停損、商品或策略。

## 批准後影響

- 不增加資金風險、權限、部位或Broker效果。
- Risk與Execution無下游動作。
- 正常結果不寄Email。

## 決策影響掃描

- Market掃描：`workspace/decision-impact-scans/tmf-market-regime-20260727-premarket.yaml`
- Portfolio掃描：`workspace/decision-impact-scans/tmf-portfolio-cash-20260727-premarket.yaml`
- 需要同步：無。
- 受影響雜湊與Automation：無變更。
- 第二次掃描結果：未發現新增項目。
- 未處理項目：0。
