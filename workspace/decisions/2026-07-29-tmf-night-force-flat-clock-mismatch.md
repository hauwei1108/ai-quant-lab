---
decision_id: tmf-night-force-flat-20260729-0500
created_at: 2026-07-29T05:04:38+08:00
owner: Execution Agent_and_Risk Agent
status: blocked
decision_type: 緊急降低風險與重大異常升級
impact_scan_status: blocked
unresolved_items: 2
---

# TMF夜盤強制歸零報價時鐘不一致

## 建議

維持停止新增風險及曝險監控PAUSED。市場資料與本機時鐘同步、以及重大異常Outbox送達回執均完成前，不恢復任何Paper曝險作業。

## 證據

- 04:58的明確TMFH6 Quote被Market CLI標記為stale，因來源時間晚於本機，Broker拒絕停損監控與強制平倉。
- 05:00後完整夜盤Summary重建的夜盤Snapshot與日夜盤彙總Snapshot皆為零口、零部位；Risk monitor為approved／normal。
- 重大異常Outbox已建立但Gmail Connector無可用回執。

## 風險與替代方案

不以過期或時間錯誤行情執行Paper平倉，避免以不可驗證價格污染Event Chain。不能以成本、報告或通知失敗覆寫Risk與Broker Gate。

## 批准後影響

不變更任何策略、Policy、Context、Risk、Broker、通知或Live權限；僅維持既有停止新風險邊界。

## 決策影響掃描

- 掃描紀錄：`workspace/decision-impact-scans/tmf-night-force-flat-20260729-0500-final-rescan.yaml`
- 需要同步：市場時鐘修正與Outbox送達回執。
- 不需修改及理由：無治理或權限變更。
- 受影響雜湊與Automation：既有Context、Protocol與活動Policy已驗證；Automation已持久化為PAUSED。
- 測試與Audit：Audit通過，含4項既有非阻斷legacy gaps。
- 第二次掃描結果：仍有2項外部處理未完成。
- 未處理項目：2

## 人類決定

不需要新交易批准；待市場時鐘與通知送達問題獲可稽核修正後再解除阻斷。
