---
decision_schema_version: 1
decision_id: shioaji-1-7-cloud-runtime-release-20260811
created_at: 2026-08-11T18:46:59+08:00
owner: AI Hedge Fund Manager
status: approved_in_implementation
impact_scan_status: completed
unresolved_items: 0
decision_type: external_broker_sdk_and_runtime_image
decision_source: 使用者批准升級 Shioaji、允許 AWS 真實唯讀登入與行情驗證，並要求將上版流程建立為 Skill
supersedes: null
related_decision: aws-linux-container-runtime-20260811
authority_effect: none
investment_decision: false
risk_approval: false
execution_authorization: false
paper_expansion_permitted: false
live_effect: none
---

# Shioaji 1.7 Cloud Runtime Release

## Human Decision

使用者批准把 Cloud Runtime 的 Shioaji 從 `1.2.8` 升至官方 `1.7.2`，並允許使用既有 Secrets Manager 憑證進行一次真實、無 CA、無委託、立即登出的 Broker 與 Market 唯讀相容性驗證。上版流程必須收斂為 Repository Skill，供之後重複使用。

## Selected Scope

1. Adapter 同時支援舊版與 1.7 登入契約；1.7 不再傳遞已被官方移除的 `fetch_contract`。
2. 所有登入固定 `subscribe_trade=false`，不啟用 CA、不暴露一般交易命令。
3. Runtime Base Image 改用固定 digest 的 Chainguard Python development image，以降低 Debian Runtime OS 漏洞；候選仍須以 ECR ARM64 child digest 完成掃描。
4. GitHub Actions 只建置並自動部署 Development。Operational 仍只接受本人批准的 exact ECR index digest。
5. 真實相容性 probe 只經 `scripts/cloud.ps1 validate-shioaji` 的固定 Broker／Market Tool 契約執行；秘密與 Context 只存在於 Host `/run` 與一次性 Container。
6. 候選只要仍有 Critical finding、唯讀登入／行情失敗、輸出識別資訊、清理失敗或安全斷言不成立，就不得進入 Operational。

## Bounded Impact Scan

- 權限、資金與 Live：不增加交易、Paper、Live、Risk 或資金權限；`transaction_authority=false`、`live_effect=none` 維持不變。
- Broker、Execution 與 Reconciliation：Broker Tool 仍是唯一券商出口；不修改下單授權、取消、委託狀態或 Reconciliation 契約。
- Market：只驗證既有 `production_market_data` 唯讀合約查詢；不產生投資判斷或新增 Exposure。
- Runtime 與回滾：新 Image 使用 immutable digest；保留 previous digest 回滾。Development 與 Operational 權限隔離不變。
- Secret 與資料：只使用既有兩個 Shioaji Secret，值不進 Repository、EBS、Snapshot、Docker inspect 或回傳輸出；probe 不掛載持久 SQLite／Workspace。
- Tool 與 Skill：新增固定 `validate-shioaji` 控制動作與 `deploy-ai-quant-lab-cloud-runtime` Skill，不新增任意 Shell 或公開端點。

## Release Boundary

程式測試、Image 建置、ECR scan 與真實唯讀 probe 全部通過後，仍須由使用者批准候選 exact digest 才能部署 Operational。這份 Decision 不構成 `operational_ready`、Paper 或 Live 放行。
