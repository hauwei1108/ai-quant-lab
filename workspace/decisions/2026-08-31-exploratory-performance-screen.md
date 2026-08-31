# Coverage 不足策略的探索損益分流

日期：2026-08-31
決策者：Repository Owner

## 問題

既有 Research Factory 把正式 Coverage 門檻同時當成「是否能正式升級」與「是否能查看探索損益」
的門檻，導致資料與規則完整、但樣本略低於正式要求的策略，在不知道歷史方向與成本後結果前就
停止。這降低研究學習速度，但不是 Qualification 標準本身的問題。

## 選項與決定

- 保持原流程：最能避免小樣本誤判，但大量 Coverage Reject 永遠不知道是 No Edge 還是證據不足。
- 分成探索與正式兩層：資料完整且規則已凍結者可先看一次探索損益；正式升級仍維持原 Coverage、
  OOS、近期、成本、穩定性、AWS Development 與安全標準。

Owner 選擇第二種。真正不能接受的失敗是探索結果被誤用來取得 Strategy、Qualification、Paper、
Risk、Broker、Execution 或 Live 權限。

## 生效範圍

1. Coverage 仍是正式 Candidate 登錄及其後生命週期的硬門檻。
2. Coverage 不足但資料契約、時間戳、完整往返、成本與原凍結 Hypothesis 都可驗證時，可在已公開
   的 Discovery／Pre-holdout 區間執行一次 `exploratory_performance_screen`。
3. final holdout 保持封存；不得看結果後改參數、方向、Regime、成本或持有期。
4. 舊 Reject 與 Validation Decision 不覆寫；Reassessment 是另一份研究記憶。
5. 探索結果只分為 negative、weak／sparse、promising／unqualified 或 not measurable。
6. 本次先對 `tx-bear-opening-vwap-acceptance-short@0.1.0` 開放精確綁定的探索 Run；其他 Engine
   必須逐一完成相同隔離，不能自動繼承。

## 完成標準

- Rule、Research／Backtest Skill、Agent 與 Workflow 使用同一分流語意。
- Backtest Artifact 綁定原 Candidate、Hypothesis、Coverage、Config、資料與 Engine SHA。
- final holdout、Signal、Strategy、Validation、Paper、Risk、Broker、Automation、Deployment 與 Live
  均無效果。
- 至少一條舊 Coverage Reject 依原規則完成可重現探索損益，且目標測試通過。
