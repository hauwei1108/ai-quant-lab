---
name: backtest-strategy
description: 讓 Backtest Agent 對已登錄的策略 Idea 使用 backtest CLI 執行可重現回測，保存資料版本、參數、成本、轉倉規則與績效證據。當 Candidate 狀態為 idea 並收到正式回測任務時使用。
---

# 回測策略

1. 讀取 `agents/backtest/AGENT.md`、`rules/research-sample-recency.md`、Candidate 與 `tools/backtest/CLI.md`。
2. 驗證資料完整性、交易時段、契約轉倉、成本假設及 Candidate 凍結的參數空間。
3. 若 Candidate 使用 Regime，驗證規格版本存在，且歷史標記只使用當日及以前資料。
4. 先固定測試設計；若為前瞻 Shadow，先依版本化 Protocol 呼叫 `backtest fingerprint`，完全相符後才可呼叫 `backtest run`。
5. 有狀態策略先核對進場、持有、退出優先序與禁止同期間反手，再檢查完整往返交易和退出原因。
6. 保存完整執行識別碼、Regime 規格、各 Regime 曝險與績效，不只保留最佳結果。
7. 分開保存舊資料機制／壓力結果與近期時間序 OOS 結果；最後未看窗口只有原策略不變且前一階段達標時才開啟一次。
8. 使用 `backtest compare` 比較基準與事前固定的合理參數範圍。
9. 每週批次前瞻觀察須一次納入所有尚未處理的完整交易日；沒有新資料時記錄等待，不建立空回測。狀態更新必須在 `workspace/observations/states/` 新增不可變 State 並驗證 `supersedes` 鏈，不得覆寫舊檔。
10. 將證據交給 Validation Agent，不自行宣告策略合格。

若CLI尚未實作、資料版本不明、Fingerprint不符或存在未來資訊，標記失敗並停止；普通Shadow Gate淘汰保存Observation或Run，只有資料污染、Runtime損壞、權限錯誤或重大跨角色阻塞才另建Incident與Handoff。
