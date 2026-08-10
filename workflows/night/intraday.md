# TMF夜盤盤中 Workflow

## 固定綁定

- Context：`workspace/context/experimental-paper-tmf-night-1.3.0.yaml`
- Protocol：`workspace/observations/protocols/tmf-night-price-shock-experimental-paper-v4.yaml`
- Engine Fingerprint：`acc2073d2cf70ff959aa6b735f845e406c6d7347d30f924b7ab95fb644f7f2f0`
- 任一綁定、Qualification或Signal的05:00後零部位目標不一致時，禁止新增風險。

## 15:00 Entry State Gate

1. 依`workflows/governance/automation-validation.md`先對主要預定時間15:00執行
   `report automation-watchdog`；只有`run_primary`或15:03唯一一次
   `retry_authorized`才建立`night-entry-state-gate`
   啟動Ledger，並驗證14:15盤前Run、其terminal Ledger、Regime、Signal、Portfolio
   決策、永豐完整日盤Session Evidence、夜盤Context、Protocol及Engine Fingerprint。前置Ledger不存在、逾時或非
   `completed`時，強制記錄`blocked_missing_dependency`與cash。
2. 以Market CLI取得15:00後明確TMF契約的新鮮唯讀Quote；Quote必須在夜盤時段且不超過15秒。
3. 以日盤Context最新收盤零部位Snapshot與夜盤Context當前Snapshot執行`broker paper-aggregate-snapshots`。日盤未歸零、交易日不一致或共用帳戶總口數不符即停止。
4. Signal為現金時只記錄`no_exposure`並短路，不呼叫外部行情輪詢。
5. Signal非現金時，Portfolio Agent以最新Quote決定明確LMT、保護停損及不超過4,000元的預定損失；先以正式Codex Automation Tool將夜盤曝險Monitor
   `ai-quant-lab-tmf-experimental-paper-3`設為`ACTIVE`，再用
   `report automation-control-plane-confirm`重讀並封存Paper狀態轉移Evidence。在
   `portfolio record`、`risk evaluate`或任何開倉前，必須以該Confirmation通過
   `report automation-gate --new-risk --control-plane-record <Evidence>`並綁定14:15
   terminal Ledger。依序執行`portfolio record`、`risk evaluate --automation-gate <Gate>`、
   `risk authorize-execution --automation-gate <同一Gate>`、`broker execution-submit --dry-run`
   及正式本地Paper submit；`activation_pending`不得建立新風險。
6. 使用`paper-settle`處理限價觸及。未觸及即維持submitted，不得改MKT追價。
7. 只有存在submitted委託或非零部位時維持五分鐘曝險Monitor；全部為零時以正式Tool暫停並
   建立Confirmation。交易安全Run、監控狀態及Reconcile完成後，依Outcome使用`safe_cash`、
   `risk_rejected_zero_order_reconciled`或`protected_exposure_monitored`建立
   `night-entry-state-gate`Terminal；Memory非同步完成，AI Cost只在有可信Usage時通知；不執行每日全Repository Audit。

## 有曝險時每五分鐘

1. 依Automation Validation Workflow建立`night-exposure-monitor`啟動Ledger，取得新鮮夜盤Quote；凌晨00:00至05:00必須映射回前一交易日。
2. 依序執行`paper-settle`、`paper-monitor-stops`、`paper-snapshot`、`paper-aggregate-snapshots`與`risk monitor`。
3. Risk拒絕時只允許`paper-risk-exit`降低部位，不得新增或反轉。
4. 每次確認事件鏈、委託、部位、保護停損與共用帳戶口數一致。
5. 連續曝險歸零後立即暫停Monitor，封存terminal Ledger；正常輪詢不寄Email。

## 04:45至05:00分層強制歸零

1. 04:45由主要歸零Automation建立`night-force-flat-precheck`：停止全部新風險、核對Event
   Chain／submitted／部位／保護停損／Quote能力；先用正式Automation Tool暫停一般夜盤
   Monitor並重讀確認，使04:45後只由分層歸零接管。控制面確認失敗必須記為異常，但不得阻止
   取消、停損或歸零。取消仍未成交的開倉委託。零曝險可用
   `safe_cash`短路；有曝險時使用`protected_exposure_monitored`，不得等待Memory、Audit或Cost。
2. 04:50建立`night-force-flat-primary`主要歸零；只有缺少Start Ledger時，04:52可由
   Watchdog取得一次不可變Retry Claim。先`paper-monitor-stops`，再`paper-close-session`，
   產生Snapshot與Execution Reconcile；完成後只能是`flat_reconciled`。
3. 04:55由不同Automation ID
   `ai-quant-lab-tmf-experimental-paper-8`建立獨立`night-force-flat-safety`。它不得信任
   04:50文字結論，必須重新讀取Event Chain、submitted、部位與Reconcile；若仍有曝險，
   立即重做取消、停損與`paper-close-session`等降低風險動作。
4. 05:00由另一個獨立Automation ID
   `ai-quant-lab-tmf-experimental-paper-9`建立`night-zero-exposure-verification`，以最終
   Snapshot及Reconcile證明零submitted與零部位。非零、狀態不明、事件鏈損壞或逾時均為重大異常，
   `completed_with_major_anomaly`或`failed_closed`不得計入Readiness；仍可繼續取消、停損與
   降低部位。
5. 四個固定安全排程都要有自己的Start、交易安全Run及Terminal。任一缺失、Outcome語意失敗
   或交易安全狀態不符使夜盤Canary歸零。

成本Observation失敗不得阻止停損、Risk Exit、取消或強制歸零。

Automation狀態切換必須使用正式Codex Automation Tool，隨後以
`report automation-control-plane-confirm`重讀及封存Paper狀態轉移。無法確認時停止下一輪
新風險；不得用直接修改TOML冒充正式控制面。取消、停損、降低部位與強制歸零不等待此治理證據。
