---
name: triage-operational-incident
description: 分析AI Quant Lab營運告警與Incident的現在時間、事件順序、Release、Cycle、Schedule、Lease、Dependency及交易安全影響。當收到重大異常信、排程失敗、狀態不明、漏跑、逾時、重複執行或Runtime中斷並需要失敗關閉處置時使用。
---

# 分流營運 Incident

## 第一動作

完整讀取`workflows/governance/alert-triage.md`，取得並記錄目前`Asia/Taipei`時間。
時間、時區或順序未驗證前，根因只能標記`unknown`。

## 流程

1. 讀取告警Artifact、Outbox、Receipt及其SHA-256，不只看Email主旨或建立時間。
2. 執行`ops health`、`ops release verify`、`ops cycle status`、
   `ops schedule watchdog`與`ops dependency status`。
3. 建立事件時間線：預定時間、Claim、Start、Heartbeat、Terminal、告警及目前時間。
4. 判斷是否存在submitted委託、非零部位或未知曝險；營運Skill本身不得呼叫Broker。
5. 有交易安全風險時，轉交Execution Agent依既有Risk／Broker Workflow執行取消、停損、
   Status、Reconcile或歸零；不得因Audit、成本或Email失敗延遲安全動作。
6. 缺Start、Lease過期、缺Terminal或Dependency失敗時，維持新風險停止並保存Incident。
7. 根因必須由可驗證Evidence支持；時區差、Scheduler故障、程式缺陷或外部服務問題不得猜測。
8. 修復後建立新Scenario Trace並重跑直接相關Preflight與測試；只有重大權限、外部Contract或部署變更才另建重大Decision。
9. Report 建立去識別 SQLite Alert 後，由活動 Release 核准的 AWS CloudWatch／SNS 路徑告警；正式路徑不得依賴本機 Credential Store 或 Connector。

## Watchdog邊界

AWS Watchdog 只能偵測、以同一 exact digest 重建與告警。不得由 Incident 分流流程啟動投資 Agent、選策略、呼叫 Risk、
呼叫Broker、存取秘密、重送委託或建立新風險。
