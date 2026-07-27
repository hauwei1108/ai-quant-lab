---
decision_id: email-notification-connector-2026-07-25
created_at: 2026-07-25T08:40:00+08:00
owner: AI Hedge Fund Manager
status: provider_approved_pending_connection
decision_type: external_notification_connector
---

# 異常Email通知連接器批准

## 已完成

Report CLI可建立去識別化、冪等、不可覆寫的Email Outbox，並驗證事件與來源證據。Repository不保存實際收件地址，外部傳送預設關閉。

## 人類批准

AI Hedge Fund Manager於2026-07-25明確選擇Gmail OAuth Connector。Repository仍只保存`recipient_alias: fund_manager`，不得保存實際Email地址。

## 尚待連接

插件安裝請求已取得人類確認，但工具尚未回報安裝完成，也尚未完成OAuth授權。因此本決定不宣稱技術連接已成功。完成後仍須在Connector端設定收件者，並以不含投資訊號或帳戶資訊的測試Alert驗證送達與稽核紀錄。


## 連接完成前的效果

所有Alert固定留在`awaiting_approved_connector`，Agent可產生通知證據但不會對外寄送。此待決事項不影響研究與前瞻觀察，但會阻止Paper正式啟動。

## 安全邊界

- 不新增Email密碼、App Password或收件地址環境變數。
- 不在Repository保存地址、OAuth Token或個人帳號。
- Connector只取得寄信所需最小權限，必須可撤銷並保存外寄結果。
- 技術驗證完成以前，`delivery_status`不得改成已送達。
