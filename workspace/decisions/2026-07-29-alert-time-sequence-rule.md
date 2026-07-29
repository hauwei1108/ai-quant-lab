---
decision_id: alert-time-sequence-rule-20260729
created_at: 2026-07-29T09:05:00+08:00
owner: AI Hedge Fund Manager
status: approved
decision_type: 治理鐵律
impact_scan_status: completed
unresolved_items: 0
---

# 告警與分析必先確認目前時間

## 建議

所有告警與異常分析在任何根因、嚴重度、交易影響或排程影響判斷之前，先記錄台北目前時間，並依事件、通知與排程的時區及先後順序分類為歷史、進行中、未來預定或未知。

## 證據

2026-07-29報價時鐘異常分析中，雖已正確讀取本機時間，仍把當日稍後的夜盤盤前／進場排程表述得過於像立即風險。需要將時間序列判定提升為不可跳過的治理規則。

## 風險與替代方案

不要求時間不明時延遲停損、取消、降低部位或Kill Switch；這些安全動作可先執行。禁止的是在時間不明時增加風險、恢復交易或宣稱根因與先後關係已確認。

## 批准後影響

更新治理規則、總控憲章與投資團隊Skill，新增通用告警時間序列Workflow；不改變策略、Context、Risk、Broker、通知權限或任何Automation排程。

## 決策影響掃描

- 初始掃描：`workspace/decision-impact-scans/alert-time-sequence-rule-20260729-initial.yaml`
- 最終掃描：`workspace/decision-impact-scans/alert-time-sequence-rule-20260729-final-rescan.yaml`
- 未處理項目：0

## 人類決定

使用者於2026-07-29明確要求新增此鐵律。
