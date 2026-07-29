# 自主研究候選漏斗

## 目的

讓 Agent 持續研究，但不把「每天產生很多策略」變成無限制試錯與資料探勘。每個週期可提出最多 15 個 Idea Brief，只能在看到本週期新回測結果前選最多 2 個正式 Candidate。

固定 Context：`workspace/context/autonomous-research-operations.yaml`

每輪另須讀取`rules/active-ai-cost-policy.yaml`並依`workflows/governance/ai-cost-control.md`記錄成本代理指標。最多15個Idea與2個Candidate是硬上限，不是產量目標；0個Idea或0個Candidate都是正常結果。

## 角色隔離

```text
Research Agent：Idea、去重、事前選擇
  → Backtest Agent：只執行已選 Candidate
  → Validation Agent：只驗證具獨立證據資格者
  → Review Agent：檢查 Trial 與資料重用揭露
```

Research Agent 不得同時批准自己的結果。CLI 只提供資料、登錄、計算與驗證，不選 Idea。

## 流程

1. 讀取 `workspace/context/active-investment-mandate.yaml` 指向的活動 Mandate、Strategy Library、State、既有 Validation／Readiness、Research Cycle 與失敗原因。
2. Memory Agent依研究選擇前時間執行`memory index`與研究記憶`memory recall`，提供相似假設、拒絕原因、資料重用及Tool Gap來源；不得把後來結果帶回事前選擇。
3. 以 `strategy list` 保存當時的 Library Snapshot；建立 1 至 15 個 Idea Brief，每個先計算 Hypothesis Fingerprint並與Library、歷史Cycle及Recall來源去重。
4. 在執行任何新 Backtest 前，依經濟機制、差異性、可否證性、Investment Mandate 適配性、資料需求與已登錄 Engine 可執行性，事前選最多 2 個候選草稿方向。
   - Idea淘汰與正式選擇都屬決定，必須引用完成的Decision Impact Scan；通常更新需求為空，但不得省略掃描。
5. 每個候選草稿先依`workflows/governance/session-coverage-gate.md`固定訊號、執行、持倉與歸零的 Session 覆蓋矩陣。Schema v5 草稿固定 `engine_id`、Research Lineage、Trial Governance、Regime、參數空間與 `research_coverage.minimum_eligible_regime_observations`（不得低於12）。只有日盤訊號、日盤執行的草稿可用現行 `backtest coverage` 計算完整日盤觀察；夜盤或跨 Session 草稿必須先有量測同一明確契約與必要執行價格交集的 Coverage CLI，否則建立 Tool Gap 並停止。不得把日盤 Regime 計數當成夜盤／跨 Session Evidence。
6. `coverage_insufficient` 時，記錄適用 Regime 觀察數與淘汰原因；不得 `strategy register`、不得 `backtest run`、不得為湊配額調低門檻或改寫 Regime。
7. 只有 `coverage_sufficient` 的草稿可補入雜湊綁定 Evidence 並以 `strategy register` 登錄為正式 Candidate；Backtest Agent 才可用該 Candidate 的事前固定 Config 執行 `backtest run`。
8. 若 Agent 已讀取相同家族或 Library 的歷史結果，`evaluation_use` 只能是 `exploratory_only` 或 `prospective_required`；不得聲稱相同歷史資料是獨立 OOS。
9. `exploratory_only` 或 `prospective_required` 在 Backtest 後停止於研究證據／Shadow Protocol，不得呼叫 Validation。
10. 只有 `historical_validation_allowed` 且資料未被先前選擇使用時，Validation Agent 才能依活動 Policy 執行歷史 Validation；通過可成為 `validated_candidate`。
11. 將全部 Idea、未選原因、選擇排名、Coverage、Candidate、Run、Validation、Tool Gap、Memory Recall與資料重用揭露寫入 `workspace/research/cycles/<cycle-id>/`。
12. 歷史 Validation 通過不等於符合 Experimental Paper 資格；必須以授權資本、實際候選契約、確定性 Signal Runtime、Paper Broker 與對帳能力建立 Qualification。Mandate 2.0 允許 Agent 在全部 Gate 通過後自主啟用 Experimental Paper。
13. 依`workspace/templates/ai-cost-observation.yaml`記錄Idea、Coverage、Candidate、Backtest、CLI、外部能力及無計畫重試數，再以`report ai-cost`驗證；沒有Provider Usage Evidence時Token與金額必須為null。

## Fail-closed

- 新策略沒有已登錄 Engine：建立 Tool Gap，不用臨時程式回測。
- 找不到有足夠差異且可否證的 Idea：正確結果是 0 個正式 Candidate。
- 預檢適用 Regime 觀察數不足：正確結果是 0 個正式 Candidate；不得以降低12個觀察下限、事後擴張Regime或跳過 Evidence 迴避。
- 夜盤或跨 Session 草稿只取得日盤 Regime 計數：正確結果是 `blocked` 與 Tool Gap；不得登錄 Candidate、執行完整回測或宣稱覆蓋率達標。
- Hypothesis Fingerprint 重複：淘汰或明確列為 replication。
- Candidate 欄位、Trial 數或資料重用揭露不合格：`strategy register` 必須拒絕。
- 不因 nightly 配額而硬湊 15 個 Idea 或 2 個 Candidate。
- 超過活動AI Cost Policy硬上限、模型路由不符或成本Observation捏造實際Token／金額時停止新增研究成本。
