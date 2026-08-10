# 盤前 Workflow

## 目標

在開盤前依本次任務 Context 完成資料確認、市場狀態、投資提案、風控與委託準備。

## 步驟

1. 總控依`workflows/governance/automation-validation.md`先對主要預定時間08:15
   執行`report automation-watchdog`；只有`run_primary`或08:18唯一一次
   `retry_authorized`才建立`day-pre-market`的`report automation-run --phase start`
   Ledger，並建立 `workspace/runs/` 執行紀錄
   及驗證本次 Context 完整。啟動逾時時仍保存Run，但本輪只允許cash／fail-closed。
2. Execution Agent 執行 `broker capabilities`，確認本次模式是否可用。
3. Memory Agent 依決策前時間執行 `memory index` 與任務相關 `memory recall`，將可驗證歷史、矛盾與未知事項交給 Market、Strategy及Portfolio Agent；Recall不得取代當日資料、活動Rules或任何Tool Gate。
4. Market Agent 使用 `assess-market`；必要時呼叫 `market data sync`。
5. Market Agent 產出符合Artifact契約的不可變Market Regime domain artifact，直接供Strategy與Portfolio使用，不另製例行Repository Handoff。
   - 判斷直接寫入Market domain artifact；沒有平台或權限變更時不建立治理掃描。
6. Strategy Agent 對當日可用且具生命週期資格的策略執行 `strategy evaluate`。
7. Portfolio Agent 使用 `manage-portfolio`，只使用合格 Signal 提出「持有現金」或明確委託，再以 `portfolio record` 封存。
   - Experimental Paper 開倉必須使用活動 Context 指定的委託類型。若為 LMT，價格是最大／最小可接受成交邊界；未觸及即不成交。
   - cash與orders直接寫入Portfolio domain artifact並交給Risk Tool；不需要全域治理掃描。
8. 若Portfolio Agent擬建立新風險，先用正式Codex Automation Tool將
   `ai-quant-lab-tmf-experimental-paper`設為`ACTIVE`，立即以
   `report automation-control-plane-confirm`重讀並封存Paper狀態轉移Evidence，再以該
   Confirmation執行`report automation-gate --new-risk --control-plane-record <Evidence>`。
   時效、控制面、Definition SHA-256或任何前置不通過時，將決策改為cash，不得產生
   Risk Authorization；`activation_pending`不得建立新風險。
9. 對 Portfolio CLI 產生的每筆 Proposal 執行
   `risk evaluate --automation-gate <同週期Gate>`，保存 Risk Decision。
10. Execution Agent 使用`risk authorize-execution --automation-gate <同一Gate>`及
    `execute-orders`，只接受通過風控、符合模式且具備批准的提案。
11. 依不可變Paper Execution Request、Event Chain與最新Snapshot控制盤中曝險監控Automation：
    - 存在submitted委託或開放Paper部位時，必須沿用步驟8已由正式Tool設為`ACTIVE`且仍與目前設定一致的Confirmation。
    - `flat`、零submitted委託且零開放部位時，將該Automation維持或設為`PAUSED`。
    - Automation狀態與投資狀態不一致時停止新增風險；有曝險但無法啟用時建立異常SQLite Alert。
12. Market／Portfolio／Risk／Execution、委託、部位、保護監控與Reconcile封存成交易安全
    Run後，立即使用`report automation-run --phase terminal`與本輪Start Ledger建立不可變
    交易終態；預定時間由Start Ledger取得，不重複輸入`--scheduled-at`。現金使用
    `transaction_state=safe_cash`；Risk拒絕只有零委託且完成Reconcile時使用
    `risk_rejected_zero_order_reconciled`；有新風險則使用
    `protected_exposure_monitored`並綁定同一控制面Confirmation。Memory及Live Review以
    `governance_state=async_pending`後續執行，不得回寫此交易終態；AI Cost只在有可信用量時通知，不阻止後續工作。
   - Run摘要的`portfolio_alignment.selected_strategy`只能使用Risk Proposal內完全相同的正式Strategy ID；禁止暱稱、舊名稱或自行改寫版本格式。
13. 使用 `report daily` 產生盤前摘要與待批准事項；當次交易安全或必要證據失敗依既有Gate處理，
    AI Cost通知與全Repository維護狀態不得阻止新風險或Release，也不得阻止取消、停損、降低曝險或覆寫步驟12。
14. 正常盤前結果不寄Email。只有步驟失敗或需要人類注意的異常，才可先用`report alert`將去識別告警寫入Runtime SQLite，再由活動Context批准的Go Gmail Delivery Adapter依Runtime投遞；`report alert-receipt --alert-id`只讀查詢SQLite狀態，不能人工建立回執。結果為`unknown`時不得自動重送；只有明確`failed`才可重試，未完成投遞時保留SQLite紀錄。

## 當前限制

CLI 實作狀態以 `tools/REGISTRY.yaml` 為準。Market Regime 與 Portfolio 提案仍由 Agent 決定；CLI 只驗證與封存，不替 Agent 做投資判斷。任一步驟無能力時建立 Tool Gap 並停止下游步驟。
