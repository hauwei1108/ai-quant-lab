# TMF夜盤盤中 Workflow

## 固定綁定

- Context：`workspace/context/experimental-paper-tmf-night-1.1.0.yaml`
- Protocol：`workspace/observations/protocols/tmf-night-price-shock-experimental-paper-v2.yaml`
- Engine Fingerprint：`9b6f2bff6bb923c7b56d0b21eb7b58853ae17e0bccd0e28374831ce346f756d3`
- 任一綁定、Qualification或Signal的05:00後零部位目標不一致時，禁止新增風險。

## 15:00 Entry State Gate

1. 依`workflows/governance/automation-validation.md`先對主要預定時間15:00執行
   `report automation-watchdog`；只有`run_primary`或15:03唯一一次
   `retry_authorized`才建立`night-entry-state-gate`
   啟動Ledger，並驗證14:15盤前Run、其terminal Ledger、Regime、Signal、Portfolio
   決策、夜盤Context、Protocol及Engine Fingerprint。前置Ledger不存在、逾時或非
   `completed`時，強制記錄`blocked_missing_dependency`與cash。
2. 以Market CLI取得15:00後明確TMF契約的新鮮唯讀Quote；Quote必須在夜盤時段且不超過15秒。
3. 以日盤Context最新收盤零部位Snapshot與夜盤Context當前Snapshot執行`broker paper-aggregate-snapshots`。日盤未歸零、交易日不一致或共用帳戶總口數不符即停止。
4. Signal為現金時只記錄`no_exposure`並短路，不呼叫外部行情輪詢。
5. Signal非現金時，Portfolio Agent以最新Quote決定明確LMT、保護停損及不超過4,000元的預定損失；在`portfolio record`、`risk evaluate`或任何開倉前必須先通過`report automation-gate --new-risk`並綁定14:15的terminal Ledger。依序執行`portfolio record`、`risk evaluate --automation-gate <Gate>`、`risk authorize-execution --automation-gate <同一Gate>`、`broker execution-submit --dry-run`及正式本地Paper submit。
6. 使用`paper-settle`處理限價觸及。未觸及即維持submitted，不得改MKT追價。
7. 只有存在submitted委託或非零部位時，才啟用五分鐘曝險Monitor；全部為零時立即暫停。所有Run、監控狀態及控制面驗證完成後，建立`night-entry-state-gate` terminal Ledger；若有新風險，terminal前必須是`verified_active`。

## 有曝險時每五分鐘

1. 依Automation Validation Workflow建立`night-exposure-monitor`啟動Ledger，取得新鮮夜盤Quote；凌晨00:00至05:00必須映射回前一交易日。
2. 依序執行`paper-settle`、`paper-monitor-stops`、`paper-snapshot`、`paper-aggregate-snapshots`與`risk monitor`。
3. Risk拒絕時只允許`paper-risk-exit`降低部位，不得新增或反轉。
4. 每次確認事件鏈、委託、部位、保護停損與共用帳戶口數一致。
5. 連續曝險歸零後立即暫停Monitor，封存terminal Ledger；正常輪詢不寄Email。

## 04:55至05:00強制歸零

1. 以夜盤起始交易日作為cycle，先對04:55主要預定時間執行
   `report automation-watchdog`；04:56只允許一次缺Start Ledger的安全重試，再建立
   `night-force-flat`啟動Ledger。此Ledger必須在05:00前完成；逾時不准增加任何風險，並使Canary失敗。
2. 先從Event Chain與Snapshot驗證是否仍有開放部位；零開放部位時`paper-monitor-stops`不得要求報價。仍有部位才取得新鮮明確契約Quote。
3. 先執行`paper-monitor-stops`，再執行`paper-close-session`，不可顛倒。
4. 取消仍未成交的開倉委託，禁止在04:55後建立任何新風險。
5. 產生Snapshot與Reconcile、封存terminal Ledger；任何非零部位、狀態不明或逾05:00立即建立異常Outbox。

成本Observation失敗不得阻止停損、Risk Exit、取消或強制歸零。

Automation狀態切換優先使用Codex Automation Tool；Handler不可用時，依`rules/automation-change-control.md`受控修改既有Automation的`status`與`updated_at`，重新解析TOML、核對其餘欄位並同步Registry雜湊。ACTIVE仍須先滿足本Workflow的submitted委託或非零部位條件。
