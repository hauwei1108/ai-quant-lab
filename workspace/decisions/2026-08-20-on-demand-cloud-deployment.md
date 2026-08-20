---
decision_schema_version: 1
decision_id: on-demand-cloud-deployment-20260820
created_at: 2026-08-20T12:03:41+08:00
owner: AI Hedge Fund Manager
status: approved
impact_scan_status: completed
unresolved_items: 0
decision_type: cloud_deployment_transport
decision_source: 使用者選擇 A，以一切從簡、最快達到研究與 Experimental Paper 目的
runtime_release_trigger: explicit_dispatch
infrastructure_deployment: aws_cli_short_lived_sso
automatic_infrastructure_broker: retired
authority_effect: deployment_transport_only
investment_decision: false
risk_approval: false
execution_authorization: false
paper_expansion_permitted: false
live_effect: none
---

# On-demand Cloud Deployment

## Human Decision

使用者決定停止追求「每次推送 main 都自動部署」，改採最短的按需路徑：

1. 程式推送到 `main` 不會自動發布 Runtime。
2. 任務明確需要新 Runtime 時，由 Agent dispatch 既有 GitHub OIDC Workflow，繼續使用 exact digest、漏洞掃描、固定 SSM Document、健康檢查與失敗回復。
3. CloudFormation 基礎設施變更由 Agent 使用 AWS IAM Identity Center 的短期 SSO，先建立並檢查 change set，再執行精確目標；不維護額外的 Preview／Apply／Status Lambda Broker。
4. 已在 bootstrap 階段但未正式使用的 infrastructure-change 控制堆疊、Workflow、Roles、Bucket、程式與測試全部退役，不等待 Lambda 配額。

## Safety Boundary

- 不建立或保存長期 AWS Access Key，也不把登入碼、秘密或帳號能力寫入聊天或 Repository。
- Runtime 仍固定 `transaction_authority=false`、`live_effect=none`；部署不授予 Paper、Risk、Broker、Execution 或 Live 權限。
- 刪除、替換、IAM、Secret、交易 Runtime 或不可逆變更，仍需在當前任務取得精確人類決定；一般可回復變更由 Agent 自主完成。
- Image 仍使用 ECR immutable exact digest；ARM64 child 的 Critical 或 High finding 非零時停止。
- 發布失敗保持舊版；若已切換則回復，回復不健康時停止 Operational 與 Host Broker並要求 Reconciliation。

## Bounded Impact Scan

- Repository：移除未完成的 infrastructure-change Broker、Workflow、分類器、封裝器、測試與舊決策；更新 Cloud Runtime Workflow、Skill 與操作文件。
- AWS：只退役 `ai-quant-lab-infrastructure-change` bootstrap 控制堆疊及其未使用資源；主 `ai-quant-lab` Stack 不改動。
- GitHub：Repository 不再引用 infrastructure-plan／infrastructure-release；即使既有空環境仍存在也無 Workflow 或 AWS Role 可使用。保留 runtime-release、cloud-operations 與 paper。
- Research／Paper：這次變更不升級策略、不啟用排程、不送單；完成後回到 Experimental Paper 主線。
