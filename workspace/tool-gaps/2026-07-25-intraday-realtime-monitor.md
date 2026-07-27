---
tool_gap_id: intraday-realtime-monitor-20260725
created_at: 2026-07-25T10:40:00+08:00
owner: Risk Agent
status: implemented_pending_market_session_verification
severity: blocking_live
workflow: workflows/daily/intraday.md
---

# 缺少即時盤中行情與持倉監控能力

## 缺口

現行排程只有盤前與盤後。Paper Broker 使用完整日盤 OHLC 保守重建成交、停損與收盤歸零，不能驗證即時報價新鮮度、盤中停損反應、委託延遲或券商回報同步，因此不得宣稱 Agent 正在盤中持續監控。

## 所需 CLI 契約

```text
market quote --product <product> --contract <contract>
broker execution-status --context <context> --client-order-id <id>
risk monitor --positions <fresh-snapshot> --context <context>
```

另需交易時段內的週期性 Workflow，順序固定為 Quote／Snapshot → Risk Monitor → 必要的受控退出 → Reconcile。所有輸入必須含時區、資料年齡、明確契約與不可變證據雜湊。

## 已完成

- `market contracts`以永豐正式市場資料唯讀登入列出明確到期契約，排除R1／R2；不查帳戶、不訂閱交易、不下單。
- `market quote`保存含時區、來源／接收時間、秒級資料年齡、Vendor／Canonical Contract及SHA-256可驗證Context的不可變Artifact。
- `paper-settle`、`paper-monitor-stops`及`paper-snapshot`接受新鮮且明確契約一致的Quote；未觸及ROD限價保持submitted。
- `risk monitor`的Decision已綁定Context SHA-256；拒絕後只能由`paper-risk-exit`把現有Paper部位降至零。
- 已建立台北工作日盤中每5分鐘喚醒的Automation；無曝險或不在08:45–13:45時不登入外部行情。
- Market 19項、Broker 43項及Risk 25項離線測試涵蓋fresh／stale、官方保證金、即時限價成交、停損標價、Risk拒絕受控退出及無正式Broker存取。

## 外部驗證狀態

2026-07-25週末已成功取得`TMFH6`／`TMF202608`契約清單。實際Quote因來源時間晚於本機約83分鐘而被`freshness` Gate以Exit Code 4阻斷，證明時鐘異常不會被誤當即時價。

第一次Live前仍須在下一個實際日盤完成：

- fresh Quote與資料年齡驗證。
- 真實時間順序的未觸及→觸及Paper限價事件。
- 停損與Risk拒絕退出演練。
- 盤中Automation至少一個完整循環及對帳。

因此能力實作已完成，但本Gap在交易時段外部驗證前仍維持`blocking_live`，不阻止零資金Experimental Paper。
