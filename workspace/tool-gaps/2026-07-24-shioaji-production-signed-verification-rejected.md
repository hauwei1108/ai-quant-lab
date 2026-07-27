---
gap_id: shioaji-production-signed-verification-rejected-20260724
created_at: 2026-07-24T15:39:43+08:00
reported_by: Execution Agent
workflow: broker-futures-signed-readonly-verification
step: production-readonly-accounts
status: resolved
---

# 永豐正式環境拒絕 signed 唯讀確認

## 已完成的前置證據

- 期貨模擬登入成功。
- 一口 TXFR1 模擬委託結果：`Submitted / 00`。
- 模擬測試完成時間：2026-07-24 15:31:14 Asia/Taipei。
- 正式唯讀查詢時間：2026-07-24 15:39:42 Asia/Taipei，已超過官方建議的五分鐘等待。

## 阻擋證據

- 命令：`broker accounts --context workspace/context/current-task.yaml`
- Broker Tool Run ID：`54e6313cd13f4e4098047e5a1868bf62`
- 結果：`authentication_rejected`
- 安全訊息：永豐拒絕登入憑證或權限
- `signed`：未知，沒有取得帳戶清單

## 影響

無法確認期貨帳戶是否已由 `signed=false` 更新為 `signed=true`。不得繼續查詢 balance、positions 或執行任何下游券商流程。

## 安全停止

- 沒有重試登入。
- 沒有查詢餘額、保證金、部位或成交。
- 沒有送出、修改或取消任何正式或模擬委託。
- 沒有啟用 CA、取得商品合約或訂閱交易事件。
- 沒有輸出秘密、帳號或個人資料。

## 人類或券商處理事項

1. 至永豐期貨 API 簽署中心確認測試報告是否已顯示通過。
2. 確認目前 API Key 已開通正式環境與所需權限，且未過期、撤銷或受 IP 限制。
3. 若簽署中心尚在處理，等待狀態更新後再明確授權一次唯讀 `broker accounts`。
4. 不要在聊天中貼出新憑證。

## 解決結果

使用者已撤銷先前暴露的憑證、建立新 Key／Secret、更新程序環境並完全重啟 Codex。2026-07-24 15:45 重新驗證：

- `broker health`：成功，Run ID `3e9fac7896844bd18de5ad8185043fc7`。
- `broker accounts`：成功，Run ID `d4ce21780f2f47d89047f811b4a52880`。
- 正式環境期貨帳戶：1 個。
- 預設期貨帳戶：是。
- `signed=true`。
- 帳戶識別資訊：已遮蔽。
- 沒有查詢餘額、部位或送出委託。

本阻擋已解除。
