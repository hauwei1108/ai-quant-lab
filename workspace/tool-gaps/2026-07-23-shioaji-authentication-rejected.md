---
gap_id: broker-shioaji-authentication-rejected-20260723
created_at: 2026-07-23T22:31:29+08:00
reported_by: Execution Agent
workflow: broker-readonly-bootstrap
step: external-validation
status: resolved
---

# Shioaji 唯讀登入遭拒

## 解決結果

使用者更新 Windows 使用者環境後，2026-07-23 22:40 重新驗證：

- `broker health`：成功。
- `broker capabilities`：正式環境登入成功。
- 找到 1 個期貨帳戶。

原登入阻擋已解除。後續阻擋已轉至：

`workspace/tool-gaps/2026-07-23-shioaji-futures-account-unsigned.md`

## 需要的能力

Broker CLI 必須以程序環境中的 `SHIOAJI_API_KEY` 與 `SHIOAJI_SECRET_KEY` 登入永豐，才能查詢期貨帳戶能力、保證金與部位。

## 目前證據

- Shioaji SDK：1.2.8，可用。
- 兩個必要環境變數：可用；未回傳內容、格式、長度或前綴。
- `broker health`：成功。
- `broker capabilities`：連續兩次回傳 `authentication_rejected`。
- Windows 時區：Taipei Standard Time。
- Windows 對時間伺服器偏差：約 2.51 秒，不足以解釋一般登入時間逾時。
- Broker CLI 未啟用 CA、未抓取契約、未訂閱交易事件。

## 影響

無法確認真實期貨帳戶、保證金與未平倉部位。依治理規則，`accounts`、`balance`、`positions` 及所有下游流程停止。

## 人類處理事項

1. 在永豐 API 管理頁撤銷任何曾暴露的舊 Key。
2. 建立或確認新的 API Key：
   - 已選擇正確的期貨帳戶。
   - 允許正式環境登入，供真實帳務唯讀查詢。
   - 權限設定允許所需帳務查詢。
   - 允許 IP 設定涵蓋目前連線來源。
   - Key 尚未過期或被撤銷。
3. 只在 Windows 使用者環境更新：
   - `SHIOAJI_API_KEY`
   - `SHIOAJI_SECRET_KEY`
4. 不在聊天中貼出新值。
5. 完全重啟 Codex 後重新執行 `broker capabilities`。

## 安全停止

- 沒有建立、修改或取消委託。
- 沒有呼叫 `accounts`、`balance` 或 `positions`。
- 沒有輸出帳號、身分證、姓名、秘密或券商原始錯誤。
- 不以直接 SDK 呼叫或 `.env` 繞過 Broker CLI。
