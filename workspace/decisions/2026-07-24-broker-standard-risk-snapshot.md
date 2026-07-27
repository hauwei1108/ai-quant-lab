---
decision_id: broker-standard-risk-snapshot-2026-07-24
task_id: risk-standard-broker-snapshot-validation-2026-07-24
decided_at: 2026-07-24T15:55:29+08:00
status: implemented
owner: AI Hedge Fund Manager
---

# 決策

將 `broker snapshot` 納入 Broker CLI 正式唯讀能力，作為 Risk Tool 的標準帳務輸入。

## 邊界

- 只接受 `mode: production_read_only`。
- 只寫入 `workspace/risk/snapshots/*.json`。
- Snapshot 不可覆寫。
- dry-run 不登入、不寫檔。
- 不包含帳號、姓名、身分證或秘密。
- 不提供任何委託能力。

## 驗證

- Broker 測試：18/18。
- 全平台測試：60/60。
- 真實永豐 Snapshot：成功。
- Risk 直接讀取：成功。
- 零可用保證金：不可覆寫拒絕。
