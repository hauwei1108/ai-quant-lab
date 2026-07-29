---
name: research-strategy
description: 讓 Research Agent 研究台灣期貨策略構想，將市場現象轉成包含策略角色、Regime、明確規則、參數範圍與失效條件的可否證假設。當使用者要求研究新策略、Review Agent 提出研究題目或研究 Pipeline 需要 Idea 時使用。
---

# 研究策略構想

1. 讀取 `rules/strategy-lifecycle.md`、任務 Context 與 `agents/research/AGENT.md`。
2. 在看本週期新結果前使用 Memory Recall 與 Strategy Library 檢查相似假設、拒絕原因、Trial 及資料重用；保存 Recall Artifact。
3. 使用 Market CLI 取得可驗證資料，不以單一近期圖形提出策略。
4. 事前指定 `return_seeking`、`regime_specialist` 或 `hedge`；不得依結果改角色。
5. 寫明經濟或行為假設、進出場概念、商品、頻率、成本與可能失效原因。
6. 指定版本化 Regime 規格，並事前聲明適用 Regime、禁止 Regime、訊號衝突結果、Regime 改變時的退出規則、最低信心與現金退路。
7. 定義有限參數空間，禁止先看回測結果再補寫理由。
8. 先依`rules/session-scope-integrity.md`與`workflows/governance/session-coverage-gate.md`記錄訊號、執行、持倉與歸零的 Session 覆蓋矩陣；單一日盤／夜盤 Context 不得縮減 Operating Scope。
9. 對事前選定方向建立 Schema v5 Candidate 草稿與固定 Config。只有日盤訊號、日盤執行的策略，才可用現行 `backtest coverage` 檢查至少12個適用 Regime 完整日盤觀察；夜盤或跨 Session 策略必須先有包含同一明確契約與執行價格的交集 Coverage CLI，否則建立 Tool Gap 並停止，不建立正式 Candidate。
10. Coverage達標時，將雜湊綁定 Evidence 寫入 Candidate 的 `research_coverage`，再以 `strategy register` 登錄 `idea`。
10. 建立交接給 Backtest Agent。

不得執行有績效的回測、驗證、決定資金或交易；`backtest coverage`僅是無績效、無訊號的確定性資料覆蓋檢查。
