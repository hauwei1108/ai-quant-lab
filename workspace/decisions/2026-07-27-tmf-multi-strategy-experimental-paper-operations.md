---
decision_id: tmf-multi-strategy-experimental-paper-operations-20260727
created_at: 2026-07-27T13:58:02+08:00
owner: Validation Agent_and_Portfolio Agent
status: approved_pending_propagation
decision_type: experimental_paper_portfolio_operations
impact_scan_status: in_progress
unresolved_items: 6
---

# TMF 雙策略 Experimental Paper 營運決策

## 決定

自下一個完整交易週期起，將下列兩個已具 `experimental_paper` 與
`portfolio_eligible=true` 資格的 TMF 日內策略交由 Portfolio Agent 每日共同評估：

- `tmf-prior-day-carry-intraday` 0.1.0
- `tmf-prior-day-price-shock-intraday-reversal` 0.1.0

採用事前凍結的 `agreement_then_cash` 組合規則：

1. 只有一個策略產生合格非 `flat` 訊號時，選該策略。
2. 兩個策略同向時，選 Carry；全帳戶仍只允許一口。
3. 兩個策略反向時，持有現金。
4. 兩個策略皆為 `flat` 或任一必要證據無法驗證時，持有現金。
5. 不得用當日或歷史實現損益臨時改選策略。

本決定不提高資金、單筆風險、每日風險、回撤、保證金利用率或總口數上限，
不授予 Live、正式券商登入或真實資金權限。

## 證據

- 事前計畫：`workspace/validation/plans/tmf-carry-price-shock-portfolio-comparison-1.0.0.yaml`
  - SHA-256：`f08150c428d9c3b9b3fa132a2994fff898e1fb82f3323961a9bb168f59d537ff`
- 不可變比較結果：`workspace/validation/portfolio-comparisons/portfolio-comparison-b9db1c70e9986f992a17.json`
  - SHA-256：`f6251cb3db2cddc1f5b6d69ed973851481decb73b60758bd0c03536a947e70d2`
  - 共同觀察 357 日、活躍聯集損益相關 0.1996、活躍重疊率 0.2329。
  - 候選策略獨有活躍日 13 日、反向衝突 11 日，規則均轉為現金。
  - 主方案歷史帳戶損益 48,520 元、Sharpe 1.0049、最大回撤 22,860 元、
    最差單日 -13,270 元、最大一口、最大保證金利用率 15.92%。
  - 12 項事前門檻全數通過，CLI 結論為 `qualified_for_portfolio_agent_review`。
- 兩策略各自的 Experimental Paper Qualification 與帳戶風險壓測均已通過。

## 風險與替代方案

- 歷史資料已被研究使用，只能視為探索性組合證據；真正成效必須由後續 Paper
  的前瞻訊號、成交、未成交、停損、對帳及操作穩定性驗證。
- Carry 優先只處理同向重疊，不代表 Carry 永久優於另一策略。
- 若任何策略資格、Runtime、Regime、明確契約、風控或事件鏈失效，退回現金。
- 若雙策略營運整合無法完整同步，維持既有單策略 Context，不開始新風險。

## 批准後影響

- 建立新的版本化雙策略 Paper Context 與 Protocol。
- 將固定 Config、Qualification、Strategy State、Execution Profile 與組合比較證據綁定雜湊。
- 更新盤前、盤中狀態閘門、曝險監控與盤後 Automation Prompt。
- 從下一個完整交易週期才允許產生雙策略 Portfolio 決策；不改寫 2026-07-27
  已完成的單策略盤前現金決定。
- 完成 CLI 測試、YAML／JSON 驗證、Repository Audit、Memory Audit 與第二次影響掃描。

## 決策影響掃描

- 掃描記錄：`workspace/decision-impact-scans/tmf-multi-strategy-experimental-paper-operations-20260727.yaml`
- 需要同步：Context、Selector／Mirror、Protocol、營運報告與交接、四個 Automation Prompt、
  測試／Audit／Memory。
- 不需修改：Investment Mandate、Risk Policy、策略版本、策略生命週期、Broker Policy、
  Agent 權限與 Live Gate；理由是總帳戶上限不變且兩策略已分別取得 Experimental Paper 資格。
- 目前狀態：尚在傳播，不得以本決定開始新風險。

