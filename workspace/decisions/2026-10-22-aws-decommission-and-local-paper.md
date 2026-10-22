---
decision_schema_version: 1
decision_id: aws-decommission-and-local-paper-20261022
date: 2026-10-22
owner: Repository Owner
status: recorded_owner_decision_local_platform_pending
decision_source: Owner said in the Claude Code session on 2026-10-21 that after the refactor the project should be taken off AWS, Paper should later run on the Owner's own machine and the AWS resources be kept for a crypto project; on 2026-10-22 the Owner said the AWS services this project used had already been taken down by the Owner, the refactor must continue, and the Owner will run Paper locally later.
authority_effect: no_change_to_paper_or_live_authority
investment_decision: false
risk_approval: false
execution_authorization: false
live_effect: none
---

# AWS 撤除與 Paper 移至本機

## Owner 決定（本次對話，2026-10-21 與 2026-10-22）

1. 這個專案掛在 AWS 上的服務由 Owner 親自撤除，於 2026-10-22 告知已完成。撤除不是由 Agent 規劃或執行；本 session 沒有查過 AWS，撤除後哪些資源還在是 `UNKNOWN`（Owner 說 AWS 資源要留給加密貨幣專案）。
2. 架構 review 的重構繼續完成（`2026-10-21-architecture-review-remediation.md` 的批次），不因撤除而停。
3. Paper 之後由 Owner 自行在本機運行。本機平台（Windows 主機上的 WSL2 或 Linux 主機）尚未選定，是 Owner 決定；Agent 先以 plan-change 提方案。

## 效果

- Paper 現在是停止狀態：沒有 Runtime 在跑，`workspace/releases/paper-current.yaml` 記的 `paper-go-takeover-20261020-07175ab0` 是最後一個 AWS Release，只剩歷史意義；`paper-status`、`/deploy` 與 AWS 部署 workflow 目前沒有目標。
- Paper 與 Live 權限不變：Paper 權限仍只來自版本化的 Decision、Context 與 Release；Live 關閉。本機運行不是新的交易權限，恢復 Paper 仍要走活動 Release 與 Paper 入場檢查（`paper-ops`）。
- AWS 上最後的 Runtime Evidence（SQLite、WAL、S3 的 log）是否在撤除前匯出，本 session 不知道（`UNKNOWN`）。沒有匯出就只剩 Git 內的 Decision 與 Release 紀錄，不補造。

## 明確不包含

- 本機平台的選擇、安裝與啟動（Owner 決定與執行）。
- 刪除或改寫 AWS 部署程式（`deploy/aws`、AWS workflow、`paper-status` skill）：等本機方案核准後，依「取代即刪除」一起處理，不先刪。
- 任何 Live 相關工作。

## 下一步

Agent 以 plan-change 提出「本機 Paper 控制面」方案：盤點控制面對 AWS 服務的實際依賴（秘密、告警、log 上傳、映像來源、遠端命令入口）、B8（Go 單一控制者）在本機平台上還剩哪些工作、以及 AWS 專用程式的刪除範圍；Owner 核准後才動手。
