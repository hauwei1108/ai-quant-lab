---
decision_id: tmf-price-shock-experimental-paper-readiness-20260727
created_at: 2026-07-27T13:34:30+08:00
owner: Validation Agent_and_Portfolio Agent
status: approved
decision_type: experimental_paper_qualification_preparation
impact_scan_status: completed
unresolved_items: 0
---

# TMF 價格衝擊日內反轉 Experimental Paper 資格準備

## 決定

`tmf-prior-day-price-shock-intraday-reversal 0.1.0`的事前探索門檻全部通過，因此進入 Experimental Paper 完整資格閘門評估。

本決定授權 Agent 在既有 Mandate 2.0.1 的絕對風險上限內完成：

- 封存 Backtest 至 Validation 的探索證據交接。
- 建立不產生委託的 Experimental Paper Planning Context。
- 以一口 TMF、20 萬元、每筆最大預定損失 4,000 元執行 Risk Stress。
- 驗證確定性 Signal Runtime 與既有 Paper Broker／Reconciliation 能力。
- 若所有 Tool Gate 均通過，由 Validation Agent 與 Portfolio Agent 自主啟用 Experimental Paper 生命週期。

## 不授權

- 不修改目前 Carry 的活動 Paper Context 或當日決策。
- 不建立 Paper、Simulation 或 Live 委託。
- 不使用真實資金、不啟用 Live、不提高任何風險上限。
- 不因歷史探索結果而宣稱獨立 OOS 或 Live 資格。

## 必要平台修正

Risk Stress 原先只以 Carry Engine ID 辨識同日開平倉，無法正確評估新的零隔夜反轉 Engine。此缺口屬使用者已批准之價格衝擊 Engine 的必要風險配套，必須：

- 依回測的同日開平倉與零隔夜證據啟用日內 OHLC 停損模型。
- 將現行 Mandate 2.0.1 納入分層風險檢查。
- 讓 Strategy Qualification 接受現行 Mandate 2.0.1。
- 增加回歸測試，禁止假通過。

## 決策影響掃描

- 掃描：`workspace/decision-impact-scans/price-shock-experimental-paper-readiness-20260727.yaml`
- Risk／Strategy配套、Execution Profile、Planning Context、Qualification、198項Tool測試、Memory Audit與Repository Audit均已完成；第二次掃描未發現未處理項目，本決定已完整生效。
