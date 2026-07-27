---
gap_id: risk-monitor-idempotency-artifact-hash-20260728
created_at: 2026-07-28T06:58:30+08:00
reported_by: Review Agent
workflow: workflows/night/post-session.md
step: 共用帳戶Risk Monitor與Evidence驗證
status: open
---

# 缺少的 Tool 能力

Risk CLI 的 `monitor` 未能對相同 Context、Snapshot與Policy產生可重現的Decision ID，且CLI回傳的產物SHA-256不等於實際寫入檔案的SHA-256。

## 需要的 CLI 契約

- 相同 Context、Snapshot及Risk Policy重播時回傳相同Decision ID，或明確把時間相依欄位納入契約與Evidence。
- `data.sha256`必須等於`data.artifact`實際檔案的SHA-256。
- Report Audit必須能檢查Risk CLI回傳產物雜湊與落地檔案一致性。

## 為何阻塞

兩次`risk monitor`都判定共用20萬元Paper帳戶為`approved／normal`且零口，但相同輸入先後建立`risk-071b9d752469798398a9`與`risk-a431a5ccc296e2924692`。兩次CLI回傳雜湊也分別與實際檔案不符，違反確定性與寫入產物可稽核契約。

在此缺口解除前，Risk結果可用於確認當下零曝險，但不得作為新增風險或Live Evidence充分性的依據。

## 不可採用的繞過方式

- 不修改Risk Decision或手工替換其雜湊。
- 不以人工文字宣稱冪等或Evidence已完整通過。
- 不直接匯入Risk Tool程式或臨時修正CLI。
- 不因兩次結果都是`approved`而忽略契約不一致。

## 建議建立順序

1. 另開平台開發任務重現`risk monitor`的Decision ID與SHA-256計算路徑。
2. 先修正CLI產物雜湊，再固定相同輸入的冪等識別規則。
3. 增加回歸測試與Report Audit檢查。
4. 修復後重新執行本夜盤共用Snapshot的Risk Monitor與Audit，完成Decision Impact Scan後才恢復新增風險。
