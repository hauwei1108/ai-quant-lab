# 盤後 Workflow

## 目標

完成帳務核對、決策檢討、Agent 績效與改善建議。

## 步驟

1. Review Agent依`workflows/governance/automation-validation.md`先對18:45主要時間
   執行`report automation-watchdog`；18:50只允許缺Start Ledger時取得一次重試，
   再建立`day-post-market`
   啟動Ledger，再取得當日Context、domain artifacts、重大Handoff、Risk Decision與Tool run。
2. 正式唯讀模式使用 `broker reconcile`；Paper 模式先以同日不可變 Market Summary 依序執行 `paper-settle`、`paper-monitor-stops`、`paper-close-eod`、`paper-snapshot`、`risk monitor` 與 `execution-reconcile`。
3. 收盤後任何非零部位、交易日／Session／商品／契約／OHLC等決策關鍵欄位不一致、事件鏈
   損壞、Snapshot 過期或 Risk 拒絕都停止後續新風險並建立異常SQLite Alert。跨來源只有成交量不同
   時保存差值診斷警告，不單獨停止新風險或寄重大異常信；不得使用任意百分比容忍值掩蓋
   差異。只將通過Go Report CLI驗證且尚無送達結果的SQLite Alert透過Gmail投遞，並以
   `report alert-receipt --alert-id`查詢Runtime自動寫入的狀態；結果不明不得重送，明確失敗才可重試。確認零部位與Reconcile完成後立即建立交易安全Run，並以
   `transaction_state=flat_reconciled`、`governance_state=async_pending`封存
   `day-post-market`Terminal；Memory及Live Review不得延後此安全終態，AI Cost只在有可信Usage時通知；不執行每日全Repository Audit。
4. 使用 `review-operations` 分離投資損益、策略問題、執行問題與流程違規。
5. Validation Agent 與 Portfolio Agent依 `workflows/live/readiness.md` 更新 Live Evidence Sufficiency；它只能提出建議，不能啟用 Live。
   - Review改善建議與Live Evidence結論寫入各自domain artifact；只有實際改變Policy、Context、Strategy、Tool、Automation或權限時才另建重大Decision。
6. 使用 `report daily` 產生日報。
7. Review與對帳完成後，Memory Agent依週期完成時間執行`memory index`；只有具有多項來源、跨週期重複且已核對的現象才可用`memory propose`建立待驗證教訓。
8. 執行`memory audit`驗證當次Index；當日流程只核對本Cycle的Context、交易事件鏈、Snapshot、Risk、成交、Reconciliation、Memory Index及必要Receipt，不掃描全部歷史Artifact。
9. 當日submitted委託與開放部位均已歸零且對帳完成後，先驗證
   `ai-quant-lab-tmf-experimental-paper`的設定雜湊與目標狀態。設定已是`PAUSED`時記錄
   `configuration_verified_state_transition_not_required`；此為零曝險降風險無動作證據，
   不宣稱Scheduler Runtime已驗證，且目前Run無法取得正式Handler不單獨構成重大異常。
   只有設定不是`PAUSED`且確實需要狀態轉移時，才透過正式Codex Automation Tool設為
   `PAUSED`，再以`report automation-control-plane-confirm`封存轉移。若仍有曝險、決策
   關鍵對帳失敗或必要狀態轉移無法確認，建立異常SQLite Alert並阻止下一輪新風險。
10. 只有取得實際Provider Usage Evidence、發生明確成本Incident或進行週期性預算檢討時才記錄成本；不建立全為`null`的例行Observation。
11. 步驟4至10是非同步治理，完成後建立當日唯一一份治理最終Run；它必須引用步驟3不可變
    交易安全Terminal、當日Context、最終Snapshot、Execution Reconcile、分策略與組合Live
    Readiness、Memory Index/Audit、Automation安全狀態、可用時的AI Cost通知、異常與
    待人類批准事項。交易或當次證據失敗時標記`async_failed`並依風險停止條件處理；AI Cost通知與全Repository維護狀態不得阻止後續工作，也不得把已安全
    歸零的交易Terminal改成失敗或重新建立。
12. 建立最終Run後重新執行`report daily`，確認最終Run已納入日報；若失敗，標記`async_failed`並通知，不得回寫或否定步驟3已完成的交易安全終態。全Repository `report audit`只在使用者明確要求、Repository維護或Milestone時手動執行。
13. 將需提高絕對風險上限、投入資金、第一次 Live 或重大異常後重啟的事項建立 Decision，等待人類批准。
14. 將可研究的題目交給 Research Agent，不在 Review 或 Memory 階段直接改策略。
15. 以步驟3已建立的`day-post-market`交易安全Terminal執行
    `report automation-readiness`驗證`day-pre-market`、`day-open-state-gate`、
    `day-close-state-gate`與`day-post-market`。未通過時只能標記
    `operational_not_ready`，不得把當日說成正常Automation完成；再以
    `report automation-canary`更新連續完整日盤週期數。

## 當前限制

實作狀態以 `tools/REGISTRY.yaml` 為準。資料不足時只回報缺口，不得推測績效。
