# 自主研究候選漏斗

## 目的

讓 Agent 持續研究，但不把「每天產生很多策略」變成無限制試錯與資料探勘。每個週期可提出最多 15 個 Idea Brief，只能在看到本週期新回測結果前選最多 2 個正式 Candidate。

使用本次明確建立且通過驗證的 Research Context；目前沒有活動 Context 時只可規劃，不得產生正式 Candidate 或執行投資流程。

最多15個Idea與2個Candidate是防止無限制搜尋的硬上限，不是產量目標；0個Idea或0個Candidate都是正常結果。不為缺少Provider用量而建立空的成本Artifact。

## 角色隔離

```text
Research Agent：Idea、去重、事前選擇
  → Backtest Agent：只執行已選 Candidate
  → Validation Agent：只驗證具獨立證據資格者
  → Review Agent：檢查 Trial 與資料重用揭露
```

Research Agent 不得同時批准自己的結果。CLI 只提供資料、登錄、計算與驗證，不選 Idea。

## 流程

1. 讀取本次 Research Context 明確綁定的 Mandate、Strategy Library、State、既有 Validation／Readiness、Research Cycle 與失敗原因；不得以歷史檔案補成活動綁定。
2. Memory Agent依研究選擇前時間執行`memory index`與研究記憶`memory recall`，提供相似假設、拒絕原因、資料重用及Tool Gap來源；不得把後來結果帶回事前選擇。
3. 以 `strategy list` 保存當時的 Library Snapshot；建立 1 至 15 個 Idea Brief，每個先計算 Hypothesis Fingerprint並與Library、歷史Cycle及Recall來源去重。
4. 在執行任何新 Backtest 前，依經濟機制、差異性、可否證性、Investment Mandate 適配性、資料需求與已登錄 Engine 可執行性，事前選最多 2 個候選草稿方向。
   - Idea淘汰與正式選擇直接記錄理由，不建立全域治理掃描。
5. 每個候選草稿固定實際Signal、Execution、Holding與Exit Exposure，並依`rules/research-sample-recency.md`事前固定舊資料壓力用途、近期時間序OOS與最後未看樣本。Schema v5草稿固定`engine_id`、Research Lineage、Trial Governance、Regime、參數空間與最低觀察要求。純日盤歸零草稿使用日盤Coverage；夜盤或跨Session草稿才要求同一契約與必要執行價格交集，缺少能力時建立Tool Gap並停止該Candidate。
6. `coverage_insufficient` 時，記錄適用 Regime 觀察數與原因；不得 `strategy register`、不得為湊配額調低門檻或改寫 Regime。若資料完整、無未來資訊且原凍結規則可重建完整往返，可依 `rules/research-sample-recency.md` 對已公開區間執行一次 `exploratory_performance_screen`；這只判斷是否值得補證據，不代表正式 Edge。
7. 只有 `coverage_sufficient` 的草稿可補入雜湊綁定 Evidence 並以 `strategy register` 登錄為正式 Candidate；Backtest Agent 才可用該 Candidate 的事前固定 Config 執行 `backtest run`。
8. 若 Agent 已讀取相同家族或 Library 的歷史結果，`evaluation_use` 只能是 `exploratory_only` 或 `prospective_required`；不得聲稱相同歷史資料是獨立 OOS。
9. `exploratory_only`、`exploratory_performance_screen` 或 `prospective_required` 在 Backtest 後停止於研究證據／Shadow Protocol，不得呼叫 Validation。
10. 只有 `historical_validation_allowed` 且資料未被先前選擇使用時，Validation Agent 才能依活動 Policy 執行歷史 Validation；通過可成為 `validated_candidate`。
11. 將全部 Idea、未選原因、選擇排名、Coverage、Candidate、Run、Validation、Tool Gap、Memory Recall與資料重用揭露寫入 `workspace/research/cycles/<cycle-id>/`。
12. 歷史 Validation 通過不等於符合 Experimental Paper 資格；必須以授權資本、實際候選契約、確定性 Signal Runtime、Paper Broker 與對帳能力建立 Qualification。Mandate 2.0 允許 Agent 在全部 Gate 通過後自主啟用 Experimental Paper。
13. 不為Provider無法提供的Token或金額建立空Observation；只在有實際Provider Usage Evidence或發生明確成本異常時記錄成本。

## Fail-closed

- 新策略沒有已登錄 Engine：建立 Tool Gap，不用臨時程式回測。
- 找不到有足夠差異且可否證的 Idea：正確結果是 0 個正式 Candidate。
- 預檢適用 Regime 觀察數不足：正確結果是 0 個正式 Candidate；不得以降低12個觀察下限、事後擴張Regime或跳過 Evidence 迴避。符合探索分流條件時可另有一次探索損益，但沒有任何資格效果。
- 夜盤或跨 Session 草稿只取得日盤 Regime 計數：正確結果是 `blocked` 與 Tool Gap；不得登錄 Candidate、執行完整回測或宣稱覆蓋率達標。
- Hypothesis Fingerprint 重複：淘汰或明確列為 replication。
- Candidate 欄位、Trial 數或資料重用揭露不合格：`strategy register` 必須拒絕。
- 不因 nightly 配額而硬湊 15 個 Idea 或 2 個 Candidate。
- AI用量超過活動Cost Policy門檻時只通知並照常工作；模型路由不符或成本Observation捏造實際Token／金額仍屬證據或設定錯誤，必須停止該錯誤路徑。
