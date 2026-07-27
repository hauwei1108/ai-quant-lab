---
decision_id: gmail-alert-delivery-activation-2026-07-26
created_at: 2026-07-26T00:15:20+08:00
owner: AI Hedge Fund Manager
status: approved
decision_type: external_notification_activation
impact_scan_status: completed
unresolved_items: 0
supersedes: email-notification-connector-2026-07-25
---

# Gmail異常告警正式啟用

## 建議

將已安裝、已完成OAuth且已通過實際送達測試的Gmail Connector，正式啟用為AI Quant Lab異常告警主要通道。正常作業只保留Codex與Repository報告；只有通過Report CLI驗證並產生Outbox的異常才可外寄。

## 證據

- Gmail Connector已回傳寄送成功。
- 測試信已由Gmail搜尋確認同時存在於已寄出與收件匣。
- AI Hedge Fund Manager已確認實際收到測試信。
- 去識別驗證紀錄：`workspace/notifications/connector-verifications/2026-07-26-gmail-oauth.yaml`。

## 風險與替代方案

- Connector不可用或未回傳成功時，不得宣稱Email已送達；Outbox保留並以Codex報告為備援。
- Repository不得保存Email地址、OAuth Token、原始Connector訊息識別碼或個人帳號。
- Gmail只負責傳送Report CLI已驗證的去識別告警，不取得投資、風控、交易、策略升級或Live權限。
- 相同Alert ID已有送達回執時不得重寄；回執衝突時停止並通知人類。

## 批准後影響

- 建立版本化Mandate與Paper Context，將Connector狀態更新為`connected_and_verified`。
- Report CLI增加獨立、不可變、去識別的`alert-receipt`。
- 三個TMF Experimental Paper排程附加Gmail App並採Outbox→Gmail→Receipt順序。
- 既有歷史Decision、Context、Handoff、Outbox與Live Readiness證據不覆寫。

## 決策影響掃描

- 掃描紀錄：`workspace/decision-impact-scans/gmail-alert-delivery-activation-20260726.yaml`
- 需要同步：第一次掃描14項；同步後重掃新增Protocol／Observation版本化1項，已完成。
- 不需修改及理由：策略、風險上限、商品、Broker、Market、Backtest與Live權限均不變。
- 受影響雜湊與Automation：
  - Mandate 2.0.1：`2b80f42cd9e8b9fcc930d606ca788c0771c7799dce9531e4f499db7e79d7baa7`
  - Context 1.3.0與current-task鏡像：`746398917a5397522d9aa830313f01134b5473afe405a7362f98d0fa8f09ed0b`
  - Protocol 5.0.0：`ccb6e5bd391d2b38abbcb34c3e5abc8319391ceba0e7cd917ee498d6160a2bcb`
  - Observation v4：`f80f6bdba69ee992dd13ce66221c26ca047b6086a84efef04cc72ab7637a9bb8`
  - Connector驗證：`c1ec6aa4b4c90d6dd1ddb2b28f327dc1942ff2d8cd15b53bae37acff10264834`
  - Automations：`ai-quant-lab`、`ai-quant-lab-tmf-experimental-paper`、`tmf-carry`均維持ACTIVE並已更新。
- 測試與Audit：189項Tool測試全數通過；Repository Audit 1024項檢查、0項新失敗、4項既有非阻斷歷史缺口。
- 第二次掃描結果：Protocol凍結舊Context的新增影響已以Protocol 5與Observation v4處理；固定點重掃未再發現新項目。
- 未處理項目：0。

## 人類決定

AI Hedge Fund Manager於2026-07-26確認收到測試信並指示執行下一步，批准在上述安全邊界內啟用異常Gmail告警。
