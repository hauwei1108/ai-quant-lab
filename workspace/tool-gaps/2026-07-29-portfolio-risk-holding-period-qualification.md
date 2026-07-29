---
gap_id: portfolio-risk-holding-period-qualification-20260729
created_at: 2026-07-29T08:41:20+08:00
owner: Portfolio Agent_and_Risk Orchestration Agent
status: open_blocking_new_risk
severity: high
---

# Portfolio與Risk持倉期間資格契約缺口

## 發現

- Portfolio CLI 1.0可建立包含LMT、ROD、明確契約、保護停損與計畫損失的Policy 1.3 Proposal。
- 但Portfolio CLI目前建立的Risk Proposal沒有`risk_qualification.overnight_position`與`risk_qualification.weekend_position`欄位。
- Risk Policy 1.3對所有開倉要求這兩個欄位為明確布林值；Risk Tool因此在2026-07-29盤前拒絕`proposal-4ebb534df2c035bbf740`。
- 本策略要求日盤收盤歸零，正確經濟意圖應為兩者皆`false`；但投資作業不得直接修改不可變Proposal、臨時改Tool或重跑Risk來繞過已發生的拒絕。

## 影響

- 本次不建立Execution Authorization、Paper委託或任何新風險。
- 日盤曝險監控維持`PAUSED`；Paper Snapshot仍為零口數、零部位。
- 兩個Signal、Market Regime與Portfolio Alignment本身仍是有效不可變證據，但不能把它們視為Risk核准。

## 所需修復

Governance Review進入平台開發模式後，先更新Portfolio CLI契約，使日內開倉Proposal可由Context／策略資格確定性封裝明確的`overnight_position: false`與`weekend_position: false`，並補齊Portfolio與Risk整合測試、Tool Registry、Audit及Decision Impact Scan。修復不得改寫本次Risk拒絕或回補2026-07-29委託。

## 證據

- Portfolio Proposal：`workspace/risk/proposals/proposal-4ebb534df2c035bbf740.json`
- Risk Decision：`workspace/risk/decisions/risk-ef200e46313123f5f14e.json`
- 活動Context：`workspace/context/experimental-paper-tmf-intraday-1.4.0.yaml`
- Risk Policy：`rules/risk-policy-1.3.0.yaml`
