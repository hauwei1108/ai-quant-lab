---
name: research-strategy
description: 讓 Research Agent 研究台灣期貨策略構想，將市場現象轉成包含策略角色、Regime、明確規則、參數範圍與失效條件的可否證假設。當使用者要求研究新策略、Review Agent 提出研究題目或研究 Pipeline 需要 Idea 時使用。
---

# 研究策略構想

1. 讀取 `rules/strategy-lifecycle.md`、`rules/research-sample-recency.md`、任務 Context 與 `agents/research/AGENT.md`。
2. 在看本週期新結果前使用 Memory Recall 與 Strategy Library 檢查相似假設、拒絕原因、Trial 及資料重用；保存 Recall Artifact。
3. 使用 Market CLI 取得可驗證資料，不以單一近期圖形提出策略。
4. 事前指定 `return_seeking`、`regime_specialist` 或 `hedge`；不得依結果改角色。
5. 寫明經濟或行為假設、進出場概念、商品、頻率、成本與可能失效原因。
6. 指定版本化 Regime 規格，並事前聲明適用 Regime、禁止 Regime、訊號衝突結果、Regime 改變時的退出規則、最低信心與現金退路。
7. 定義有限參數空間，禁止先看回測結果再補寫理由。
8. 記錄策略實際Signal、Execution、Holding與Exit的Exposure Scope；不得要求策略證明它保證不會進入的Session。
9. 在看本週期結果前固定舊資料壓力用途、近期時間序 OOS 窗口與最後未看樣本；近期窗口結束日、數量與封存方式依 Recency 規則，不把舊年代 Coverage 當成近期 Edge 的唯一生死門檻。
10. 對事前選定方向建立Schema v5 Candidate草稿與固定Config。純日盤歸零策略使用完整日盤Coverage；夜盤或跨Session策略才需要同一契約、交易日映射與執行價格交集。缺少相應Coverage CLI時建立Tool Gap並停止該Candidate。
11. Coverage達標時，將雜湊綁定 Evidence 寫入 Candidate 的 `research_coverage`，再以 `strategy register` 登錄 `idea`。
12. Coverage未達正式門檻，但資料完整、無未來資訊且能依原凍結規則重建完整往返時，可依 `rules/research-sample-recency.md` 交給 Backtest Agent 執行一次 `exploratory_performance_screen`。不得登錄 Candidate、降低門檻、改參數或開啟最後未看樣本。
13. 建立交接給 Backtest Agent，明確標示是正式 Backtest 或不具資格效果的探索損益。

Research Agent 不得自行執行或批准績效回測、驗證、決定資金或交易；`backtest coverage`仍僅是無績效、無訊號的確定性資料覆蓋檢查。
