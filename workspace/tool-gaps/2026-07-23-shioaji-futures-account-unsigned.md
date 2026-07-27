---
gap_id: broker-shioaji-futures-account-unsigned-20260723
created_at: 2026-07-23T22:41:32+08:00
reported_by: Execution Agent
workflow: broker-readonly-bootstrap
step: account-query-validation
status: resolved
---

# 永豐期貨帳戶尚未完成 API 簽署或測試

## 已通過

- 正式環境登入成功。
- Broker CLI 找到 1 個期貨帳戶。
- 帳戶識別資訊已完整遮蔽。
- 交易命令未開放。

## 阻擋證據

- 期貨帳戶 `signed` 狀態為 `false`。
- 保證金查詢遭永豐拒絕。
- Broker CLI 已新增本地安全閘門；未簽署帳戶會直接回傳 `futures_account_not_signed`。
- 部位查詢未執行。

## 影響

Execution Agent 目前只能確認正式環境登入與帳戶存在，無法讀取真實期貨保證金或部位。

## 人類處理事項

1. 至永豐 API 簽署中心完成「期貨」API 文件簽署。
2. 依永豐規定完成期貨帳戶的模擬環境 API 測試。
3. 等待永豐完成審核後，確認正式環境帳戶的 `signed` 狀態為 `true`。
4. 完成後通知 AI Quant Lab 重新執行 Broker 唯讀驗證。

股票與期貨的簽署及測試狀態是分開的；本任務只處理期貨。

## 安全停止

- 沒有建立、修改或取消委託。
- 沒有啟用 CA。
- 沒有執行部位查詢。
- 沒有輸出帳號、身分證、姓名或秘密。

## 2026-07-24 更新

- 永豐期貨模擬登入已成功。
- 一口 TXFR1 模擬測試委託已由永豐接受。
- 委託狀態：`Submitted`。
- 狀態碼：`00`。
- 正式環境未存取。

目前改為等待永豐處理測試報告；官方說明約需五分鐘。之後仍須另行取得正式唯讀授權，以 `broker accounts` 確認期貨帳戶 `signed=true`，才能解除本 Gap。

## 2026-07-24 15:39 更新

等待超過五分鐘後，正式唯讀 `broker accounts` 回傳 `authentication_rejected`，因此仍無法確認 `signed`。新的阻擋紀錄：

`workspace/tool-gaps/2026-07-24-shioaji-production-signed-verification-rejected.md`

## 2026-07-24 15:45 解決

使用者輪替憑證並重啟後，正式唯讀 `broker accounts` 成功回傳：

- 期貨帳戶數：1
- 預設期貨帳戶：是
- `signed=true`
- Run ID：`d4ce21780f2f47d89047f811b4a52880`

期貨帳戶簽署與模擬測試阻擋已解除。
