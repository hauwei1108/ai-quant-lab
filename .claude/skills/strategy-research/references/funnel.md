# 自主研究漏斗

`tools/REGISTRY.yaml` 的 `strategy.autonomous_research` 以本檔為流程說明；上限與必要欄位由 `strategy register` 強制。

## 目的與上限

讓研究可以持續，但不變成無限制試錯與資料探勘。每個研究週期最多提出 15 個 Idea Brief；在看到本週期新回測結果前，最多選 2 個正式 Candidate。這是防止無限制搜尋的硬上限，不是產量目標：0 個 Idea 或 0 個 Candidate 都是正常結果，不因配額硬湊。

需要本次明確建立且通過驗證的 Research Context，沒有就只規劃（SKILL.md「開工前」）。

## 分工

主 session 負責 Idea、去重、事前選擇，以及已選 Candidate 的回測；`strategy-validator` 只驗證具獨立證據資格者，並檢查 Trial 與資料重用揭露。沒有人批准自己的結果。CLI 只提供資料、登錄、計算與驗證，不替 Agent 選 Idea。

## 步驟

1. 讀 Research Context 明確綁定的 Mandate、Strategy Library、State、既有 Validation／Readiness、研究週期與失敗原因；不得用歷史檔案補成活動綁定。
2. 事前 Recall，見 SKILL.md 流程步驟 1。
3. 用 `strategy list` 保存 Library Snapshot；建立 1 至 15 個 Idea Brief，每個先算 Hypothesis Fingerprint，與 Library、歷史週期及 Recall 來源去重。重複者淘汰，或明確標為 replication。
4. 執行任何新 Backtest 前，依經濟機制、差異性、可否證性、Investment Mandate 適配、資料需求與已登錄 Engine 可執行性，選最多 2 個候選方向。淘汰與選擇直接記錄理由，不建立全域治理掃描。
5. 每個草稿固定 Exposure Scope 與樣本分工（`rules/research-sample-recency.md`）；Schema v5 草稿固定 `engine_id`、Research Lineage、Trial Governance、Regime、參數空間與最低觀察要求。
6. 用 `backtest coverage` 預檢：
   - `coverage_insufficient`：記錄適用 Regime 觀察數與原因；不得 `strategy register`，不得調低門檻或改寫 Regime。符合條件時可另做一次探索損益（[backtest.md](backtest.md)），它只判斷是否值得補證據，不代表正式 Edge。
   - `coverage_sufficient`：補入雜湊綁定 Evidence，以 `strategy register` 登錄；之後才以該 Candidate 的事前固定 Config 執行 `backtest run`。
7. 決定證據用途（[trials.md](trials.md)「資料重用」）。`exploratory_only`、`prospective_required` 與探索損益在 Backtest 後停止，不做 Validation。
8. 符合歷史 Validation 資格者交給 `strategy-validator`（[validation.md](validation.md)）；通過可成為 `validated_candidate`。
9. 把全部 Idea、未選原因、選擇排名、Coverage、Candidate、Run、Validation、Tool Gap、Memory Recall 與資料重用揭露寫入 `workspace/research/cycles/` 下的該週期目錄。
10. 歷史 Validation 通過不等於 Experimental Paper 資格，見 [validation.md](validation.md)「驗證之後」。

## Fail-closed

- 新策略沒有已登錄 Engine：記錄 Tool Gap，不用臨時程式回測。
- 找不到有足夠差異且可否證的 Idea：0 個正式 Candidate。
- 適用 Regime 觀察數低於 12 個下限：0 個正式 Candidate；不得降低下限、事後擴張 Regime 或跳過 Evidence。符合條件時可另做一次沒有資格效果的探索損益。
- 夜盤或跨 Session 草稿只取得日盤 Regime 計數：結果是 `blocked` 加 Tool Gap；不得登錄 Candidate、執行完整回測或宣稱 Coverage 達標。
- Candidate 欄位、Trial 數或資料重用揭露不合格：`strategy register` 會拒絕，不得繞過。

## 成本紀錄

只依實際 Provider 用量 Evidence 或明確的成本異常記錄成本。不為拿不到的 Token 或金額建立空紀錄，也不把估算值記成實際帳單；捏造實際 Token 或金額屬於證據錯誤，必須停止該路徑。用量超過活動成本政策門檻只通知，研究照常進行。
