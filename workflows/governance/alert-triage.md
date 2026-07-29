# 告警與異常時間序列判定

## 目的

避免把歷史事件、目前狀態與未來排程混為一談。此Workflow適用於所有告警、異常、Incident、Email通知、Automation狀態與使用者要求的事件分析；它不授予任何投資、Risk、Broker或Live權限。

## 強制步驟

1. 先取得目前台北時間，記為`analysis_as_of`；時間必須包含`Asia/Taipei`時區。
2. 從原始Evidence逐一擷取可用的`occurred_at`、`observed_at`、`received_at`、`created_at`、`sent_at`、`connector_accepted_at`、`scheduled_at`、`started_at`與`completed_at`。不可自行補造缺少時間。
3. 驗證每個時間的時區；夜盤00:00至05:00必須同時列出前一交易日映射與Session邊界。若本機時鐘或來源時間戳異常，明確標示，不得用推測校正。
4. 以`analysis_as_of`比較每件事，分為`historical`、`in_progress`、`future_scheduled`或`unknown`。只有已驗證實際啟動的Automation可標記`in_progress`；僅有Cron／RRULE或預定時間者一律為`future_scheduled`。
5. 再判斷告警的直接事實、可能影響、根因假設及下一步。直接事實與假設必須分開；不得用告警建立時間取代事件發生時間。
6. 將`analysis_as_of`、比較過的時間欄位、交易日／Session映射、分類結果與未知事項寫入Decision、Handoff、Run或對基金經理人的回報。若沒有產物，回報中仍必須明示。

## Fail-closed

- 時間、時區、交易日映射或實際執行狀態不可驗證時，時間序列結論為`unknown`。
- `unknown`不得作為增加風險、恢復交易、解除Kill Switch、改寫策略或宣稱根因已確認的依據。
- 停止新風險、取消、停損、降低部位與Kill Switch屬安全動作，可先執行並在事後完成時間序列記錄。

## 回報格式

至少包含：`analysis_as_of`、已驗證的歷史事件、目前狀態、未來排程、未知事項，以及各分類對交易與風控的實際影響。
