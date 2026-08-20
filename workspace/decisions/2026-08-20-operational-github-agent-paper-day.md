---
decision_schema_version: 1
decision_id: operational-github-agent-paper-day-20260820
created_at: 2026-08-20T17:45:00+08:00
owner: AI Hedge Fund Manager
status: approved_pending_operational_release
impact_scan_status: completed
unresolved_items: 0
decision_type: experimental_paper_operating_model
decision_source: 使用者逐項選定並明確同意實作最小的一日 GitHub Codex 加 AWS 連續監控方案
supersedes: github-codex-agent-paper-schedule-20260820
authority_effect: experimental_paper_only
investment_decision: repository_defined_market_and_portfolio_agents
risk_approval: false
execution_authorization: aws_runtime_simulation_only
paper_expansion_permitted: false
live_effect: none
---

# Operational GitHub Agent Paper Day

## Human Decision

使用者選定以下最小營運方式：

1. GitHub Actions 只在 Asia/Taipei 08:15 與 11:00 叫起 Repository 定義的 Codex Market／Portfolio Agents；08:20 與 11:03 只在同階段尚未成功時各重試一次。
2. AWS Runtime 自 08:30 起持續執行既有每分鐘停損／風險監控，11:06 套用盤中決策，13:45 正常平倉，13:46 由獨立程序保底歸零與對帳。
3. 市場資料、券商秘密、正式持倉與 SQLite 留在 AWS。AWS 只匯出無秘密、無帳戶識別碼、不可變且會過期的 Market／Paper Position Snapshot；Codex Job 不取得 AWS、OIDC、Broker 或 Live 權限。
4. 新鮮資料、活動 Context、正式 Release、精確策略、同日盤前決策或部位任一缺失時，盤前 cash，盤中 flatten，並只發一次既有告警。
5. 不新增 Dashboard；以 GitHub Run、CloudWatch／systemd 與 SQLite Evidence 追蹤。

## Safety Boundary

- 唯一策略 `tmf-foreign-options-agreement-only@0.1.0`，日盤 Experimental Paper，最多一口，計畫損失上限 TWD 4,000，盤中禁止新進場、換策略或改方向。
- GitHub 的 AWS 工作只可讀 `paper-inputs/*`、讀取同日 `paper-decisions/*` 做防重，以及用 AES256、If-None-Match 寫入 `paper-decisions/*`；Codex 工作與 AWS 工作使用不同 Runner。
- Runtime 只接受綁定同一 Operational Release、活動 Task Context SHA 與 Input Snapshot SHA 的決策。
- 正式啟用前的 QA 只可使用 `paper-inputs/qa/<release-id>/*` 隔離路徑演練同一套 AWS Input、GitHub Codex 與 fresh validator；其結果不得進入正式 `paper-decisions/*` 決策匣，也不得被 Runtime 消費。
- Repository Variable `AGENT_PAPER_SCHEDULE_ENABLED`、AWS 四個 systemd timers 與活動 Runtime Context 在 Operational Release／獨立 QA 通過前保持停用。
- 不授予 Live、入金、長期 AWS Access Key、提高風險上限或其他策略權限。

## Completion

第一個里程碑是在一個正式 TAIFEX 交易日驗證：08:15 Agent、11:00 Agent、AWS 盤中連續監控、13:45／13:46 歸零及完整可追蹤紀錄。是否延長至三日 Qualification 另依既有 canary 規則，不由本決策自動放行。

## Bounded Impact Scan

- GitHub：取代 validate-only Workflow 與可手動直接發布的舊 Workflow，改為分離的 materialize、Codex、fresh validate、publisher jobs。
- AWS：新增 08:10／10:55 input timer、短期 `paper-inputs` S3 inbox，以及隔離的 `paper-inputs/qa/<release-id>` 事前演練路徑；不增加 Broker 或 Live 能力。
- Runtime：新增去識別 Input Snapshot 與 Decision binding 驗證；沿用現有連續風險監控、停損、收盤平倉與對帳。
- Research：不改策略、Qualification、參數或研究結論。
