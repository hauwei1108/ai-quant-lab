# 營運 Release Freeze 規則

## 目的

讓一次 Paper 營運週期只能使用一組已凍結、可重現且可驗證的版本組合，防止
Context、Contract、策略、Tool、Automation 或 Risk 在週期中漂移。

## Release 狀態

`draft → frozen → canary → operational_ready → retired`

- `draft`：可修改，不可供 Automation Claim 或計入 Canary。
- `frozen`：所有 Binding 已雜湊固定，只能進行離線驗證與零交易權限正式Runtime Smoke。
- `canary`：Operational Preflight、獨立Operational QA、正式Runtime Smoke與設定驗證通過，可供未來 Paper 週期取得 Claim。
- `operational_ready`：同一 Release 通過規定的連續完整 Runtime Cycle；不授予 Live。
- `retired`：不得開啟新 Cycle，既有不可變 Evidence 仍須保留。

不得跳過狀態；不得將 `offline_release_ready` 解讀成 `runtime_verified`。

## 必要 Binding

每個 Release 必須固定下列項目的 Repository 相對路徑與 SHA-256：

- Operating Scope、重大 Decision、Task Context；
- Automation Contract、Protocol、策略版本；
- Tool來源或版本清單、Automation Definition；
- Risk Policy、資料政策與交易日曆；
- Preflight Manifest及其逐Scenario可執行Trace；
- 事前Operational QA Test Plan、獨立性聲明、正式Runtime Smoke、故障告警、日夜盤／跨午夜E2E與QA判定。

同一Cycle任何Binding不同即為`mixed_release`，不得計入Readiness或Canary。

## 變更

- 一般變更必須建立新`draft` Release；不得原地修改`frozen`以上Release。
- 取消、停損、強制歸零、停止新風險等緊急降風險動作可立即執行，但該Cycle不得計入Canary。
- Release變更必須執行Decision Impact Scan、相關測試、Audit與Git同步。
- Frozen Artifact、Runtime Event與已匯出Evidence不可覆寫或回填。

## 權限

- Agent只可透過`ops` CLI管理Release，不得直接下SQL。
- `ops`不得選市場、策略、資金、方向、口數，不得呼叫Risk或Broker。
- Live、正式帳務、Simulation、CA與正式委託維持由既有治理Gate控制。

## 恢復Paper新增風險

只有同一Frozen Release通過下列項目，才可提出恢復未來Paper新增風險入口：

1. 逐Scenario可執行離線Replay。
2. `ops preflight run`與`report operational-preflight`均通過。
3. Automation設定、Registry及Release Binding一致。
4. Watchdog權限證明不含投資、Risk、Broker、秘密或新風險。
5. 獨立Operational QA判定為`passed`，且正式Runtime Smoke、No-Cycle Watchdog及獨立告警均有可驗證Evidence。
6. 決策影響重掃沒有與恢復動作相關的未處理項目。

恢復只適用未來排程，不得補造錯過的市場週期。
缺少事前QA Test Plan的既有Frozen Release不得回填；必須建立新Release。

三個連續完整Cycle只建立`operational_ready_candidate`，不得自動變更Release狀態。只有
`report operational-qa`對真實Canary Evidence產生同一Release的`operational_ready: passed`
Decision後，`ops release promote-operational-ready`才可完成升級。
