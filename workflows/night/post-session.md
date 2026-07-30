# TMF夜盤收盤與檢討 Workflow

## 固定綁定

- Context：`workspace/context/experimental-paper-tmf-night-1.3.0.yaml`
- Protocol：`workspace/observations/protocols/tmf-night-price-shock-experimental-paper-v4.yaml`
- Engine Fingerprint：`acc2073d2cf70ff959aa6b735f845e406c6d7347d30f924b7ab95fb644f7f2f0`

## 時間與目標

次曆日05:05起驗證前一交易日夜盤已完整、帳務歸零且證據可重現，再分別檢討策略、執行、風控與流程。

## 步驟

1. 依Automation Validation Workflow以夜盤起始交易日及05:10主要預定時間執行
   `report automation-watchdog`；05:14只允許缺Start Ledger時取得一次重試，再建立
   `night-post-session`啟動Ledger。Market CLI只接受`requested_session: night`、`session_complete: true`且交易日映射正確的夜盤Summary。
2. 依序完成`paper-settle`、`paper-monitor-stops`、`paper-close-session`冪等重播、`paper-snapshot`與`execution-reconcile`。
3. 以同交易日的日盤最終Snapshot與夜盤最終Snapshot建立`paper-aggregate-snapshots`；確認共用帳戶口數為零、當日損益與高水位可驗證。
4. 執行`risk monitor`。非零部位、事件鏈損壞、交易日錯置、日夜盤損益未合併或Risk拒絕均為重大異常。
5. Review Agent分開評估：
   - 日盤衝擊訊號是否符合凍結條件；
   - 多方與空方的前瞻樣本，不以單日結果改規則；
   - LMT未成交、成交延遲、滑價與停損；
   - 04:45準備、04:50主要歸零、04:52一次缺Start重試、04:55獨立安全檢查及05:00零曝險；
   - 共用帳戶日損、回撤與保證金；
   - Agent、CLI、Automation與通知是否遵循流程。
6. Validation與Portfolio Agent更新該夜盤策略的Live Evidence Sufficiency；歷史仍是探索資料，Paper筆數不足不是固定等待期，但證據不足不得建議Live。
7. 日盤Post-Market取得FinMind不可變Snapshot後，以`market data reconcile`對帳同交易日
   Shioaji Session Evidence。交易日、Session、商品、契約月份與OHLC完全相符時可封存；
   只有成交量不同時保留診斷警告，不單獨停止新增風險或寄重大異常信。任一決策關鍵欄位、
   契約或完整性不符時不得回寫已完成交易，且必須停止下一個週期的新增風險、建立異常告警
   及交由Review查明。
8. 步驟2至4確認既有`night-zero-exposure-verification`、零submitted、零部位與Reconcile後，
   立即建立簡短交易安全Run，使用`transaction_state=flat_reconciled`、
   `governance_state=async_pending`封存`night-post-session`Terminal。之後再非同步完成
   Decision Impact Scan、Memory Index/Audit、Report Daily/Audit、AI Cost與Live Review；
   其失敗可阻止下一輪新風險或Release，不得回寫交易安全Terminal。
9. 零submitted且零部位時，若雜湊驗證的曝險Monitor設定已是`PAUSED`，記錄
   `configuration_verified_state_transition_not_required`，不把目前Run無法取得正式Handler
   單獨升級為重大異常，也不得宣稱Scheduler Runtime已驗證。只有設定不是`PAUSED`而確實
   需要狀態轉移時，才必須以正式Automation Tool變更並建立控制面Confirmation；Handler
   不可用則fail-closed。使用
   `report automation-readiness`要求`night-pre-session`、`night-entry-state-gate`、
   `night-force-flat-precheck`、`night-force-flat-primary`、
   `night-force-flat-safety`、`night-zero-exposure-verification`與
   `night-post-session`皆具準時、安全且語意成功的Terminal；未通過時明確標記
   `operational_not_ready`，再以`report automation-canary`更新連續完整夜盤週期數。
   正常結果不寄Email，異常才走Outbox與Gmail回執。

## 權限

本Workflow只操作本地Paper，不登入正式交易帳務、不送正式委託、不開放跨05:00或週末持倉，也不批准第一次Live。

曝險監控狀態切換使用正式Codex Automation Tool並由Report CLI封存Confirmation。歸零後設為
PAUSED屬降低風險；Confirmation只對Paper有效，不證明Scheduler已執行，也不得用於Live。
