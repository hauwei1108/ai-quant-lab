# 全部 Automation 恢復決策

## 決定

- 決定來源：AI Hedge Fund Manager 明確指示。
- 決定時間：2026-07-28 18:37（Asia/Taipei）。
- 原因：使用者確認目前已有足夠 Token。
- 恢復方式：恢復 2026-07-28 Token 額度暫停前的原始狀態。

## 恢復結果

- 10 個原本為 `ACTIVE` 的排程恢復為 `ACTIVE`。
- 2 個原本為零曝險狀態的監控排程維持 `PAUSED`：
  - `ai-quant-lab-tmf-experimental-paper`
  - `ai-quant-lab-tmf-experimental-paper-3`
- 排程時間、頻率、模型、推理強度、Prompt、Context、Protocol、交易權限與通知政策均未變更。
- 只更新實際 Automation 的 `status`、`updated_at`，以及 Registry 的狀態與 SHA-256。

## 安全邊界

- 恢復排程不等於恢復任何 Paper 部位或委託，也不會自動平倉、下單或開啟 Live。
- 既有 Workflow、Risk Tool、Broker Tool 與 Live 閘門維持原規則。
- 若恢復後發現 Token 額度再次不足，可重新執行全域暫停。

## 影響重掃

- 實際排程檔已全部重新解析。
- 12/12 Automation SHA-256 與 Registry 一致。
- 10 個排程為 `ACTIVE`，2 個為 `PAUSED`。
- 未處理項目：0。
