# 全部 Automation 暫停決策

## 決定

- 決定來源：AI Hedge Fund Manager 明確指示。
- 決定時間：2026-07-28 10:03（Asia/Taipei）。
- 原因：目前 Token 額度不足，立即停止所有 AI Quant Lab 排程消耗。
- 範圍：全部既有 12 個 Automation；包含日盤、夜盤、盤後、夜間研究與 Shadow 觀察。
- 狀態：全部設為 `PAUSED`。
- 恢復條件：只有使用者明確指示後才恢復；恢復前需重新確認 Token 額度與排程範圍。

## 安全邊界

- 不刪除排程、不改變排程時間、頻率、模型、推理強度、Prompt、Context、Protocol 或交易權限。
- 不因暫停而改變 Paper 帳戶、持倉、委託、Risk、Broker 或 Live 狀態。
- 若存在未平 Paper 委託或部位，恢復或執行必要的降低風險操作前，必須另行核對實際曝險；本次只暫停排程，不宣稱已完成平倉。
- Registry 只同步狀態、實際 Automation SHA-256 與暫停原因，不保存任何憑證。

## 受影響 Automation

| ID | 類別 | 原狀態 | 新狀態 |
|---|---|---|---|
| `ai-quant-lab` | 日盤盤前 | ACTIVE | PAUSED |
| `ai-quant-lab-tmf-experimental-paper-2` | 日盤狀態閘門 | ACTIVE | PAUSED |
| `ai-quant-lab-tmf-experimental-paper` | 日盤曝險監控 | PAUSED | PAUSED |
| `tmf-carry` | 日盤盤後 | ACTIVE | PAUSED |
| `ai-quant-lab-2` | 夜間自主研究 | ACTIVE | PAUSED |
| `tx-confirmed-reversion-shadow` | Confirmed Reversion Shadow | ACTIVE | PAUSED |
| `tx-directional-carry-shadow` | Directional Carry Shadow | ACTIVE | PAUSED |
| `ai-quant-lab-tmf-experimental-paper-4` | 夜盤盤前 | ACTIVE | PAUSED |
| `ai-quant-lab-tmf-experimental-paper-5` | 夜盤進場閘門 | ACTIVE | PAUSED |
| `ai-quant-lab-tmf-experimental-paper-3` | 夜盤曝險監控 | PAUSED | PAUSED |
| `ai-quant-lab-tmf-experimental-paper-6` | 夜盤強制歸零 | ACTIVE | PAUSED |
| `ai-quant-lab-tmf-experimental-paper-7` | 夜盤收盤檢討 | ACTIVE | PAUSED |

## 影響重掃

- 實際排程檔已全部重新解析，12/12 狀態為 `PAUSED`。
- Registry 的 12 個 Automation SHA-256 已與實際檔案重新核對。
- 只變更 `status` 與 `updated_at`；未改排程內容或交易安全邊界。
- 未處理項目：0。
