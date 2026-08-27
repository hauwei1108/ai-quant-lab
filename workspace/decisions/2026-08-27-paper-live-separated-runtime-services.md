---
decision_schema_version: 1
decision_id: paper-live-separated-runtime-services-20260827
created_at: 2026-08-27T12:10:44+08:00
owner: AI Hedge Fund Manager
status: approved_in_implementation
impact_scan_status: completed
unresolved_items: 0
decision_type: same_host_separate_paper_and_live_runtime_services
decision_source: 使用者逐題選定同一台 AWS 主機的 Paper／Live 雙服務、人工 Live promotion、依變更範圍驗證、Live 獨立風險設定及未來批准後自動日常運作
supersedes_runtime_environment_naming: operational_as_paper
refines:
  - paper-live-operation-log-and-replay-20260826
dashboard_scope: deferred
authority_effect: stopped_zero_authority_live_skeleton_only
investment_decision: false
risk_approval: false
execution_authorization: false
paper_expansion_permitted: false
live_effect: none
---

# Separate Paper and Live Runtime Services

## Human Decision

1. 同一台 AWS Linux 主機分別執行 `paper` 與 `live` Runtime；不再用一個含糊的 `operational` Container 同時代表兩者。
2. Paper 與 Live 使用不同 Container、工作目錄、SQLite、Context、排程、Log 與 Release 指標。Paper 只能掛載現有 Simulation Broker socket；Live 不得掛載 Paper socket、Shioaji／FinMind Secret 或任何交易能力。
3. 第一階段只建立預設停止的 Live 骨架，固定 `AIQL_TRANSACTION_AUTHORITY=false`、`AIQL_LIVE_EFFECT=none`。本決定不啟用 Live、不入金、不建立正式委託，也不批准 Live Risk／Broker／Execution。
4. Paper Runtime 仍由明確 dispatch 建置、掃描、驗證與發布。Live promotion 不重建 Image，只能讀取目前 `paper.current` 的 immutable exact digest，並由 GitHub `live-release` Environment、`main` branch policy、原始 actor 與重新執行 actor 都是 Repository Owner，以及固定人工確認字串共同放行後，把同一 digest 建立成停止的 Live Container。私人 Repository 方案不支援 Environment required reviewer，因此不得把 Owner-only Workflow Gate 降為一般 dispatch 或靠重跑繞過。
5. Paper 的程式、策略或設定不會自動修改 Live。未來 Live 風險上限使用獨立設定並另行取得 Owner 批准。
6. 驗證依變更內容決定：Dashboard、Log 等旁路變更只做目標測試；策略、Risk、Broker、Execution、委託或平倉行為變更，才要求對應完整 Paper 流程及 Operational Release。
7. 未來 Live 在版本與策略首次獲得明確批准後可每日自動運行，直到 Owner 暫停或安全失敗；目前不實作該啟用能力。
8. Dashboard 本次延後，不阻止 Runtime 分離。

## Bounded Impact Check

- 權限、資金與 Live：只增加停止且零權限的 Live 骨架；Live 啟用、入金、風險上限與正式券商通道仍未批准。
- Paper：既有固定策略、Simulation Broker、每日排程、最多一口、最大計畫損失 TWD 4,000、13:45／13:46 歸零行為不變。
- Broker：現有 Host Broker 只屬 Paper，Live Container 不掛其 Unix socket。未來 Live Broker 必須另案建立獨立 socket、Context、Secret 注入與 QA。
- Data：Paper 與 Live 各自保存 SQLite 與 workspace；不得複製 Paper 交易 Evidence 到 Live。只有 exact Image digest 可 promotion。
- Deployment：Paper release 與 Live promotion 使用不同 GitHub Environment、OIDC Role 與固定 SSM Document；Live promotion 沒有 Image build／push 或 Paper release 權限，且非 Repository Owner actor 或確認字串不符時 Job 不執行。
- Recovery：Paper Watchdog、rollback 與 Reconciliation Gate 不會啟動 Live。Live skeleton 必須保持 stopped；任何意外 running 狀態視為失敗。

## Completion Contract

- Repository、CloudFormation、Host control、Workflows、Skills 與文件的正式環境介面使用 `paper`；歷史 `operational` 名稱只允許存在於一次性資料／pointer 遷移、`operational_release` domain term，或由 Host control 隱藏且只為 exact-digest rollback 相容保留的 Docker 私有名稱、Container health identity、Host Broker filesystem adapter 與同步 digest pointer。這些私有相容面不得被 Live 掛載或成為新 caller 的正式介面。
- `status` 可同時回報 `paper`、`live`、`development`；Paper healthy、Live stopped、Development stopped 是第一階段正常終態。
- Live Container 有獨立目錄與 SQLite mount，不掛 Broker socket或 Secret，不能經 Host control 啟動。
- `live-runtime-promotion.yml` 只呼叫固定 Live Promotion Document，該 Document 只把目前 Paper exact digest 建立為停止的零權限 Live 骨架。
- Change scope 在 dispatch 前由 tracked diff 分類；Runtime Workflow 的建置、掃描及 health 不是完整交易日 Gate，只有交易行為變更才追加完整 Paper 週期。
- 相關 Go、Python、CloudFormation、Workflow、Shell、Secret 與 Repository hygiene 驗證通過；正式部署不得中斷進行中的 Paper Session。
