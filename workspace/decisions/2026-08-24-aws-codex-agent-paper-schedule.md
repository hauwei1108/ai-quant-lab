---
decision_schema_version: 1
decision_id: aws-codex-agent-paper-schedule-20260824
created_at: 2026-08-24T10:30:00+08:00
owner: AI Hedge Fund Manager
status: approved
impact_scan_status: completed
unresolved_items: 0
decision_type: recurring_experimental_paper_runtime_and_secret_boundary
decision_source: 使用者在逐項 Grill 後明確選擇 AWS systemd 與隔離官方 Codex container，並要求移除 GitHub Paper 排程
supersedes:
  - github-codex-agent-paper-schedule-20260820
  - daily-agent-paper-operations-20260821
  - agent-paper-timer-status-observability-20260816
authority_effect: recurring_bounded_experimental_paper
investment_decision: repository_defined_fixed_strategy_until_replaced_by_new_human_decision
risk_approval: false
execution_authorization: aws_runtime_simulation_only
paper_expansion_permitted: fixed_strategy_daily_operation_only
live_effect: none
---

# AWS Codex Agent Paper Schedule

## Human Decision

1. GitHub 只保留 Source、測試與按需部署；不再排程或產生日常 Paper 決策，舊 `Agent Paper Decisions` Workflow、OIDC role 與 S3 decision inbox 全部移除。
2. 同一台 AWS EC2 以 systemd 在 08:15 與 11:00 啟動隔離 container，執行固定版本的官方 Codex CLI、`gpt-5.6-sol` 與 Repository 的 Market／Portfolio Agent 定義。
3. Codex container 只讀去識別輸入與必要市場資料；不掛 Broker socket、Shioaji secrets、SQLite、AWS credentials 或 Live capability。Dedicated OpenAI key 只存 AWS Secrets Manager，且只經 stdin 交給同版本官方 Responses proxy companion；Codex container 本身拿不到 key。
4. 每個決策最多一次自動重試。兩次都失敗時，盤前建立 cash、盤中建立 flatten；截止時間後不得建立晚到的 enter／hold。
5. TAIFEX 休市先跳過 AI 並通知。EC2 在決策截止前恢復時由 persistent timer 補跑；截止後不補進場。
6. AWS Runtime 維持每 60 秒確定性風險檢查、13:45 正常歸零及 13:46 獨立安全歸零。重要決策／Risk／Order／Fill／Reconciliation 留在 SQLite，詳細 container log 在 CloudWatch 保留 30 天。
7. 交易日寄出盤前、盤中與收盤結果；失敗同樣通知。安全完成或 cash 不停用隔日排程；Broker／Risk／SQLite／部位／歸零或對帳不明才暫停。
8. 目前只跑 `tmf-foreign-options-agreement-only@0.1.0`、最多一口、最大計畫損失 TWD 4,000、Simulation only、Live 關閉、盤中不得換策略。

## Entry Boundary

新路徑先完成一次同 AWS exact image、同 systemd／container 邊界、零委託 rehearsal。rehearsal 與現有 Broker safety reconciliation 都成功後，下一個 TAIFEX 交易日才可啟用日常 Paper；新路徑未完成時寧可不交易，不回退 GitHub Paper 排程。
