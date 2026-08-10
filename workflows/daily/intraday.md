# 盤中 Workflow

## 目標

監控資料新鮮度、Risk 狀態、未成交委託、成交與實際部位，只在異常或政策觸發時行動。

## 步驟

1. 只在活動Context批准的交易時段內執行，並依
   `workflows/governance/automation-validation.md`先對08:45／13:45主要時間執行
   `report automation-watchdog`；08:48／13:48只允許缺Start Ledger時取得一次重試
   Claim，再建立對應狀態閘門或曝險監控
   的啟動／終態Ledger，再依狀態選擇節奏：
   - `ai-quant-lab-tmf-intraday-state-gate`只在08:45與13:45核對不可變Paper Execution Request、Event Chain與部位。
   - `flat`、零submitted委託且零開放部位時記錄`no_exposure`，不登入外部行情，且每5分鐘曝險監控必須為`PAUSED`。
   - 零曝險時若Automation狀態查詢暫時失敗，08:45第一次只保存`automation_status_unknown_no_exposure` Warning Run，不建立Handoff、治理掃描、SQLite Alert或Email；13:45只有同一交易日08:45已有相同未解除Warning且中間沒有成功驗證時，才建立異常SQLite Alert。任一次成功確認`PAUSED`即解除連續失敗。
   - 存在submitted委託或開放部位時，狀態閘門以正式Codex Automation Tool確認
     `ai-quant-lab-tmf-experimental-paper`為`ACTIVE`，再用
     `report automation-control-plane-confirm`重讀設定；不能建立Confirmation時視為控制面不明。
   - 存在submitted委託或開放部位而Automation無法確認為`ACTIVE`時，不適用零曝險延後規則；立即停止新增風險、建立異常SQLite Alert並依通知Gate外寄。
   - 每5分鐘曝險監控發現已驗證歸零時，保存最後一次交易安全Run後立即以正式Tool將自己設為
     `PAUSED`，再用`automation-control-plane-confirm`封存狀態轉移；無法確認時停止下一輪新風險，
     不得以直接改TOML冒充正式控制面。
2. 從不可變Execution Request取得明確契約，先執行`market quote`並保存唯一Artifact；不得用`R1`連續契約或自行換月。
3. Quote必須是`status=ok`、`fresh=true`、`Asia/Taipei`、年齡不超過Context上限，且Vendor／Canonical Contract與委託一致。任一失敗停止標價，先以`report alert`建立去識別SQLite Alert，再依活動Context批准的Go Gmail Delivery Adapter投遞；以`report alert-receipt --alert-id`只讀查詢結果。結果不明不得重送，明確失敗才可重試。
4. submitted Paper限價單執行`broker paper-settle`；未觸及保持submitted，觸及才建立Fill。
5. 執行`broker paper-monitor-stops`；已核准保護停損具有優先權。
6. 以同一Quote執行`broker paper-snapshot`，再以最新Snapshot執行非dry-run的`risk monitor`。
7. Risk核准時維持現況；Risk拒絕且仍有部位時，只能以`broker paper-risk-exit`綁定拒絕Decision及同一Quote退出至零，不得新增或反轉。
8. 對每筆Execution執行`execution-status`與`execution-reconcile`，保存Event Chain、
   Decision、必要domain artifact與交易安全Run；使用符合Outcome的`transaction_state`封存Terminal。
   Memory可非同步完成，AI Cost只在有可信Usage時通知；不執行每日全Repository Audit，也不得阻止任何後續工作。
9. Automation狀態不符合曝險狀態時視為營運異常：有曝險但無法啟用五分鐘監控時停止新增風險並立即通知；零曝險但無法確認暫停時依步驟1的同日兩階段規則升級，不得用持續重複Run假裝已完成成本控制，也不得把單次無曝險查詢逾時冒充資金曝險告警。所有狀態都必須封存到Automation Ledger，`ACTIVE`設定本身不構成執行證明。
10. 收盤後仍使用完整日盤依序執行`paper-settle`、`paper-monitor-stops`、`paper-close-eod`與最終Snapshot；盤中Artifact不可冒充完整日盤。
11. 帳務不一致、資料中斷、時鐘異常或事件鏈損壞時停止新風險、保持正式Kill Switch啟用並通知人類。Gmail Delivery Adapter明確失敗、結果不明或查詢不到回執時保留SQLite Alert；不得聲稱Email已送達，也不得因通知失敗恢復新風險。結果不明不得自動重送。

## 當前限制

零曝險日只在台北時間工作日08:45與13:45執行狀態閘門；只有未完成Paper委託或開放部位存在時，曝險監控Automation才每5分鐘喚醒並呼叫外部行情。它是週期性Agent，不是常駐程序；正式Live前仍須在實際開盤時取得fresh Quote，完成資料中斷、停損與Risk拒絕退出演練，且Live停損不得只依賴五分鐘Agent。
