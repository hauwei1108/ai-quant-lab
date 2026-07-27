---
tool_gap_id: sinopac-tmf-fee-evidence-20260725
created_at: 2026-07-25T12:10:00+08:00
owner: Execution Agent
status: waiting_user_evidence
severity: blocking_first_live
workflow: workflows/live/readiness.md
---

# 永豐TMF帳戶實際費率證據

## 已完成

- `market margin`已從臺灣期貨交易所正式頁面取得2026-07-06更新值：結算23,550、維持24,400、原始31,800元。
- 20萬元一口TMF使用31,800元時，保證金占初始權益15.9%，低於正常30%目標及40%硬上限。
- Paper目前採每單邊40元、來回80元的保守假設。

## 尚缺外部證據

永豐API不會直接提供個人議價手續費表；尚無真實成交可由帳務反推。第一次Live前需要下列任一項：

- 已遮蔽姓名、帳號及身分資料的永豐期貨費率契約／業務報價。
- 一筆既有TMF成交對帳中可驗證的手續費與稅費。
- 使用者明確確認的每口每邊最高總成本，並接受Risk Tool採該上限。

證據填入`workspace/templates/sinopac-tmf-fee-evidence.yaml`的新不可變實例。未完成前，Live Evidence的`account_fit_and_margin_buffer`不能標為`sufficient`。
