# 策略研究 Workflow

## 生命週期

```text
idea → backtested → experimental_paper → validated_candidate → live_eligible → live
```

## 步驟

1. Memory Agent 以研究選擇前截止時間建立 Index 與 Recall，提供相似假設、拒絕原因、資料重用及 Tool Gap；不得讀取截止時間後結果。
2. Research Agent使用`research-strategy`提出可否證假設，固定Regime規格、適用條件、策略角色、實際Signal、Execution、Holding、Exit Exposure，以及`rules/research-sample-recency.md`要求的舊資料壓力、近期OOS與最後未看樣本後建立`idea`。純日盤歸零策略不因平台另有夜盤能力而被阻塞。
3. Coverage 通過者使用 `strategy register` 登錄 Candidate 與版本。Coverage 不足但符合探索分流條件者不登錄，僅保留凍結 Research Hypothesis。
4. Backtest Agent 使用 `backtest-strategy`、固定資料版本與歷史 Regime 標記執行正式回測，或對符合 `rules/research-sample-recency.md` 的凍結假說執行一次不具資格效果的探索損益；兩者必須明確分流並輸出分 Regime 證據。
5. Validation Agent 使用 `validate-strategy` 與事前 Policy 執行完整性、近期整體樣本外優勢、Walk Forward、過度擬合、穩定性、成本及 Regime 適用性驗證；舊資料壓力結果與近期Edge分開判讀。
6. 正式 Validation 未通過者標記原因並停止。探索損益只分為 `exploratory_negative`、`exploratory_weak_or_sparse`、`exploratory_promising_unqualified` 或 `not_measurable`，不得送 Validation。
7. 歷史 Validation 通過者可標記 `validated_candidate`；若歷史資料已被研究使用，則保持探索性證據，不冒充獨立 OOS。
8. Mandate 2.0 下，`backtested` 或 `validated_candidate` 通過完整 Qualification 後，可由 Validation Agent 與 Portfolio Agent 自主啟用 `experimental_paper`；`rejected` 或 `needs_revision` 不得進入。
9. Experimental Paper 不使用真實資金，不設固定等待日數或筆數；每個完整週期都更新 Live Evidence Sufficiency。
10. 若策略要跨日盤、夜盤、休市時段或週末持倉，必須建立新策略版本並額外完成每個持有Session的資料、跳空、流動性、成本、保證金、停損不可執行區間、持倉監控、Broker退出及Risk Stress資格；通過後由Validation Agent與Portfolio Agent自主決定Paper使用，不要求人類逐策略批准。
11. 第一次 Live、實際入金、提高絕對風險上限及重大異常後重啟仍只能由人類批准。

## 當前限制

實作狀態以 `tools/REGISTRY.yaml` 為準。不得以 Notebook、臨時腳本或文字推測取代正式 CLI 結果。
歷史 Regime 由 Backtest Tool 依版本化規格計算；每日 Regime 仍由 Market Agent 判斷。
活動 Policy 2.1 不要求每個時間窗都獲利；已完成的舊 Validation Decision 不追溯重判。舊策略只能建立獨立 Reassessment，不能覆寫原 Decision。
