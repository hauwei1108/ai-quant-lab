---
decision_schema_version: 1
decision_id: github-codex-agent-paper-schedule-20260820
created_at: 2026-08-20T16:25:27+08:00
owner: AI Hedge Fund Manager
status: approved_implementation_paused
impact_scan_status: completed
unresolved_items: 2
decision_type: experimental_paper_automation_schedule
decision_source: 使用者同意以 GitHub Actions 的 Linux Runner 與官方 Codex Action 試做雲端 Agent Paper 排程
supersedes_schedule_transport: codex_automation_project_cron
authority_effect: schedule_transport_only
investment_decision: repository_defined_agents
risk_approval: false
execution_authorization: false
paper_expansion_permitted: false
live_effect: none
---

# GitHub Codex Agent Paper Schedule

## Human Decision

使用者同意將 Experimental Paper 的「叫起 Agent 做盤前／盤中決策」搬到 GitHub Actions，使用臨時 Linux Runner 執行固定版本的官方 `openai/codex-action`。這不是把投資判斷寫進 Workflow；Codex 仍必須讀取 Repository 內的 `AGENTS.md`、投資團隊 Skill、活動 Paper Context、Market Agent、Portfolio Agent、策略資格與 CLI 契約後才能決策。

已選定的最小範圍：

1. 週一至週五 Asia/Taipei `08:15`、`08:20`、`11:00`、`11:03` 由 GitHub 排程叫起，但第一階段只做決策驗證，不發布到 Paper Runtime。
2. Codex Job 不取得 AWS、OIDC、Git 寫入、Broker 或 Live 權限；它只能在 Checkout 內用已登錄 CLI 建立結構化 Paper 決策。
3. 決策會在另一台全新 Runner 重新驗證日期、階段、模擬隔離、唯一策略綁定與上限；這只形成 validate-only 結果，沒有 Publisher Job。
4. `OPENAI_API_KEY` 只可存在 GitHub Actions Secret，且只傳給固定版本官方 Codex Action。

## Safety Boundary

- 只有 `tmf-foreign-options-agreement-only@0.1.0` 日盤 Experimental Paper；最多 1 口、計畫損失上限 TWD 4,000、盤中不得換策略或改方向。
- 資料、Regime、Signal、Context、持倉或 Tool 任一無法驗證，盤前只能 cash，盤中只能 flatten。
- GitHub Workflow 無法批准 Risk、無法呼叫 Broker、無法產生 Live 效果。AWS Runtime 仍是唯一可以呼叫 Risk 與 simulation Broker 的執行者。
- Repository Variable `AGENT_PAPER_SCHEDULE_ENABLED` 不是 `true` 時，定時驗證保持 PAUSED。就算設為 `true`，現階段也只會產生 validate-only 結果，不發布、不取得 Paper 權限。
- 必須完成新 Operational Release、精確控制面驗證、獨立 QA 與最新活動 Context 核對，才可把變數設為 `true`。

## Bounded Impact Scan

- GitHub：新增 validate-only 排程 Workflow、官方 Codex Action、一個 Repository Secret 名稱與一個預設關閉的啟用變數。
- AWS：不修改 Stack、IAM、Runtime 或 S3；新 Workflow 沒有 AWS Job。
- Repository：新版 Prompt 明確綁定既有 Agent、Skill、Context 與不可變 CLI 輸出；舊 RC16 與其 Prompt／Definition 不修改。
- Research：不改策略、Qualification 或研究結論。

## Unresolved Before Activation

1. GitHub 尚無 `OPENAI_API_KEY` Secret，必須由人類直接存入 GitHub，不得傳入聊天或 Repository。
2. GitHub Runner 尚無當日市場資料、Market Regime、Signal 與實際 Paper 持倉 Snapshot 的完整雲端輸入路徑；第一次安全試跑預期可驗證 Agent／排程，但應 fail closed 為 cash／flatten，不能當作策略已可正常交易。
