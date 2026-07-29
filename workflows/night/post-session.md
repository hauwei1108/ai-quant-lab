# TMF夜盤收盤與檢討 Workflow

## 固定綁定

- Context：`workspace/context/experimental-paper-tmf-night-1.1.0.yaml`
- Protocol：`workspace/observations/protocols/tmf-night-price-shock-experimental-paper-v2.yaml`
- Engine Fingerprint：`9b6f2bff6bb923c7b56d0b21eb7b58853ae17e0bccd0e28374831ce346f756d3`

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
   - 04:55強制歸零與05:00後零曝險；
   - 共用帳戶日損、回撤與保證金；
   - Agent、CLI、Automation與通知是否遵循流程。
6. Validation與Portfolio Agent更新該夜盤策略的Live Evidence Sufficiency；歷史仍是探索資料，Paper筆數不足不是固定等待期，但證據不足不得建議Live。
7. 完成Decision Impact Scan、Memory Index/Audit、Report Daily/Audit與AI Cost Observation。
8. 全部submitted與部位歸零且對帳完成後，曝險Monitor維持暫停。封存`night-post-session` terminal Ledger後，以`report automation-readiness`要求`night-pre-session`、`night-entry-state-gate`、`night-force-flat`與`night-post-session`皆完整；未通過時明確標記`operational_not_ready`，再以`report automation-canary`更新連續完整夜盤週期數。正常結果不寄Email，異常才走Outbox與Gmail回執。

## 權限

本Workflow只操作本地Paper，不登入正式交易帳務、不送正式委託、不開放跨05:00或週末持倉，也不批准第一次Live。

曝險監控狀態切換優先使用Codex Automation Tool；Handler不可用時，依`rules/automation-change-control.md`受控修改既有Automation並重讀驗證。歸零後設為PAUSED屬降低風險；不得藉備援修改擴張新風險或Live權限。
