# Operational QA Release Gate

## 觸發條件

新增或修改Tool、Runtime、Automation、Workflow、Policy、通知、Paper／Live路徑，或準備啟用、
恢復、Canary及`operational_ready`判定時。

## 流程

1. 指派未參與該Release建置的Operational QA Agent。
2. 依`workspace/templates/operational-qa-test-plan.yaml`先建立計畫，以
   `report operational-qa-plan --plan <qa-plan.yaml>`封存後再執行測試。
3. 固定Release、Scope、Contract、Definition、Context、Policy及Tool版本與SHA-256。
4. 執行離線測試與逐情境Replay；只可得到`offline_verified`。
5. 從正式Automation控制面，以相同執行身分及Sandbox完成零交易Runtime Smoke。
6. 注入Runtime唯讀、Cycle未建立、Claim後崩潰、Terminal遺失、Outbox不可寫及通知失敗。
7. 驗證主排程與一次Retry冪等、No-Cycle Watchdog及獨立告警送達。
8. 執行日盤、夜盤、跨午夜加速E2E及全量回歸。
9. 依`workspace/templates/operational-qa-result.yaml`建立結果並執行
   `report operational-qa --result <qa-result.yaml>`。
10. 執行Operational Preflight、Audit及Decision Impact固定點重掃。
11. 事前Test Plan與可在凍結前完成的檢查通過後，才可凍結綁定該計畫的新Release；
    正式Runtime Smoke、故障告警與E2E全部完成且QA判定`passed`後，才可啟用Canary。
    `failed`與`unknown`均停止。
12. 真實Canary達門檻後，另以`operational_ready` Result封存第二個Decision；只有
    `ops release promote-operational-ready`可升級，不得由Cycle自動升級。

## 鐵律

- 測試計畫建立前產生的結果不得回填為事前Evidence。
- 互動式Shell、離線Replay、設定ACTIVE或Automation Definition一致均不能替代Runtime Smoke。
- 既有Frozen Release缺少本Gate時，不得原地補入；建立新Release。
- QA Agent不得修改受測物後立即自行重判通過。
- QA不得使用Risk、Broker或Live；故障注入固定零新增風險。
- 任一required Session缺Evidence時不得宣稱完整或E2E。
- `ops`、`report`任一QA驗證失敗均不得以人工文字或本Workflow本身覆寫。
