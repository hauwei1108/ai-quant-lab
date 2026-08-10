# Runtime Cycle 完整性規則

## 身分與範圍

每個Cycle由`release_id + trading_date`唯一識別，並明列本Cycle實際Signal、Execution、Holding與Exit Exposure。

每個固定排程嘗試由`release_id + cycle_id + schedule_id + attempt`唯一識別。
任何Agent或Scheduler必須先取得`ops schedule claim`，才可開始工作。

任何Cycle計入Canary前，該Release必須已有事前建立、雜湊固定且由獨立Operational QA Agent
判定`passed`的Test Plan；缺少、失敗、unknown或由建置者自我驗收時不得開始累積。

## 狀態機

- Cycle：`planned → running → transaction_safe → governance_pending → completed`；
  任一不可驗證狀態可轉`failed_closed`。
- Schedule：`due → claimed → running → terminal`；Lease逾期且無Terminal轉`expired`。

狀態只能前進。相同冪等鍵與相同內容可重播；不同內容衝突必須拒絕。

## Claim、Lease與Heartbeat

- Claim必須原子建立，重複Scheduler不得同時取得同一Attempt。
- Claim包含有限Lease；只有持有相同Claim Token者可Heartbeat或寫Terminal。
- 過期後是否核發下一Attempt由版本化Retry Policy決定，最多不得超過Contract。
- Watchdog只可標記缺Start、缺Heartbeat、缺Terminal、逾期及在Runtime SQLite建立Alert，
  不得啟動投資Agent或交易流程。

## Terminal與Evidence

- 交易安全Terminal必須先於非同步治理完成。
- Terminal必須記錄交易狀態、語意Outcome、Artifact引用與SHA-256。
- `completed`文字本身不是成功；Outcome與Transaction State必須符合Automation Contract。
- Runtime Event採Append-only；Artifact Outbox成功匯出後才可作為Repository Evidence。
- SQLite Runtime必須能由已匯出Event重建並得到相同Release、Cycle及Schedule狀態。

## Readiness與Canary

Readiness必須拒絕：

- 缺少實際Exposure所需Session、固定排程、Terminal或Dependency；
- Late Start、Expired Lease、控制面Unknown或不符合語意的Terminal；
- Mixed Release、Artifact雜湊漂移、資料或Context不一致；
- Operational QA缺失、不獨立、Runtime Smoke或獨立告警未通過；
- 補造、改寫或由Legacy Ledger重新標示的週期。

達到Canary週期門檻不等於Release自動升級。`operational_ready`必須另有同一Frozen Plan、
同一Release且由獨立Actor產生的`operational_ready: passed` QA Decision。

全現金是有效投資結果，但仍須完整執行該Cycle所需的交易安全與對帳路徑。

Canary所需週期與情境由事前QA Plan依Release風險、故障模式與證據目的決定。Release必要Binding改變、週期中漂移或必要情境失敗時，既有Canary證據不得冒充新Release證據。
