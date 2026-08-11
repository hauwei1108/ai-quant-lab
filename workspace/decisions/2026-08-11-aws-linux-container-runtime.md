---
decision_schema_version: 1
decision_id: aws-linux-container-runtime-20260811
created_at: 2026-08-11T12:00:00+08:00
owner: AI Hedge Fund Manager
status: approved_in_implementation
impact_scan_status: completed
unresolved_items: 0
decision_type: platform_runtime_formal_deployment
decision_source: 使用者在本 Thread 完成逐項 Grill 並指示「請開始實作」
authority_effect: deployment_transport_only
investment_decision: false
risk_approval: false
execution_authorization: false
paper_expansion_permitted: false
live_effect: none
---

# AWS Linux Container Runtime

## Human Decision

使用者批准把本機不穩定的 Go Runtime 與 Tool 執行移至 AWS，並固定以下範圍：

1. 個人、小型、成本優先的單機服務；不用 Kubernetes、多節點、高可用、RDS 或零停機部署。
2. `ap-east-2` 單一 Linux EC2，先採 ARM `t4g.small` 2 GB，不足再升 4 GB。
3. OCI Container Image 由 GitHub Actions 透過 OIDC 建置並推送 ECR；Development 自動部署，Operational 只接受人工批准的 exact digest。
4. Operational Container 常駐；Development Container 平常停止，需要 Tool、測試或回測時才啟動，兩者使用隔離的 SQLite。
5. SQLite 保留為 append-only 主資料源，置於持久 EBS；每日備份，可接受回復到前一日後再與 Broker 實況對帳。
6. EC2 只由 AWS Systems Manager 管理，不建立 SSH Key、不開 inbound port、不建立長期 AWS Access Key。
7. `FINMIND_TOKEN`、`SHIOAJI_API_KEY`、`SHIOAJI_SECRET_KEY` 由 AWS Secrets Manager 注入，不進 Image、Repository 或日誌；Development 不取得 Shioaji 機密。
8. 使用固定公網 IPv4 提供 outbound，避免 NAT Gateway 固定費；基本 CloudWatch、SNS Email 與成本告警即可。
9. 本機以固定命令查狀態、部署、回滾、啟停、讀取日誌與執行 Development Tool；不建立 Web 管理介面或公開 Tool endpoint。
10. Runtime 掛掉時不交易可接受；自動重啟仍失敗則告警並人工處理。未知委託狀態不得盲目重送，恢復後先 Reconcile。

## Implementation Choices

- Cloud Infrastructure：AWS CloudFormation；區域 Runtime 資源由 `ap-east-2` 單一 Stack 管理。因 AWS Budgets resource type 不在該區域提供，僅成本 Budget 使用 `us-east-1` 的獨立 Global Stack。
- Runtime Image：Linux ARM64，保留 Go Runtime、固定 Python Tool 與 Shioaji Linux ARM64 Adapter。
- Cloud Control Module：本機只暴露少量固定動作，SSM、Docker、ECR 與 S3 細節留在 Implementation。
- Initial Authority：雲端 Host 首次部署固定 `transaction_authority=false`、`live_effect=none`。正式 Paper／Live 必須另經 Release Binding、Operational Preflight 與獨立 QA。
- Recovery：Container `unless-stopped` 加五分鐘 Watchdog 自動重啟，重啟後仍失敗則告警；SQLite 使用不隨 EC2 刪除的獨立 EBS，完整性失敗時 fail closed，不以重建資料庫掩蓋。

## Bounded Impact Scan

- 權限、資金與 Live：不增加投資、Risk、Broker、Paper 或 Live 權限；Live 保持關閉。
- Risk、Broker、Execution、Reconciliation：Broker Tool 仍是唯一出口；Development 無 Shioaji 機密；正式恢復語意保持先 Status／Reconcile、禁止盲目重送。
- Context、Policy、Strategy 與 CLI：投資領域契約不變；新增的 Cloud Control Interface 只包裝部署與 Development Tool 呼叫。
- 部署、Automation 與回滾：新增 ECR digest、SSM 管理、獨立 Development／Operational Container、previous-digest 回滾與 GitHub OIDC。
- Secret、通知與資料：只允許既有三項秘密；SQLite 留在加密 EBS，備份為每日 Snapshot；告警只進 SNS／CloudWatch。
- Windows 路徑：在雲端 Operational Release 完成前仍是可回復候選；Linux 路徑通過後，同一替代批次移除 Windows SCM／ProgramData／Credential Store 現行引用，不建立相容副本。

## Release Boundary

Repository、Image 與離線測試完成只構成候選。正式啟用必須完成版本化 Preflight、同身分雲端 Runtime Smoke、故障告警、資料持久性與回滾測試，以及未參與建置的獨立 Operational QA。這份 Decision 本身不授予交易權限。
