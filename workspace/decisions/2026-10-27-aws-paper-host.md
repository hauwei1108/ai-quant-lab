---
decision_schema_version: 1
decision_id: aws-paper-host-20261027
date: 2026-10-27
owner: Repository Owner
status: approved_for_aws_paper_host
decision_source: On 2026-10-27 the Owner chose, in the project chat, a dedicated AWS live machine for this project while sharing the crypto-quant-lab research machine ("好的 那就這樣規劃"), then approved the plan-change proposal workspace/plans/2026-10-27-aws-paper-host.md with the recommended options D1-D4 by merging PR #137.
supersedes_in_part: aws-decommission-and-local-paper-20261022
authority_effect: no_change_to_paper_or_live_authority
investment_decision: false
risk_approval: false
execution_authorization: false
live_effect: none
---

# Paper 主機改放 AWS 台北的專用 EC2

## Owner 決定（2026-10-27）

1. Paper 主機是 ap-east-2 的一台 ai-quant-lab 專用 EC2，不和 crypto-quant-lab 的實盤機 `i-0505322df6b72ab44` 共用。這取代 `2026-10-22-aws-decommission-and-local-paper.md` 第 3 項「Paper 之後由 Owner 自行在本機運行」中的主機位置；該決定的核准範圍（Linux + systemd + Docker、`aiql-agent-paper` 為唯一控制面、本機建置映像、journald、主機告警 spool、秘密放 `/etc/aiql/secrets`、AWS 部署程式刪除）全部沿用。
2. EC2 只提供機器、網路、磁碟、Elastic IP、Session Manager 登入與每日快照（`deploy/aws-host/template.yaml`）。不恢復 ECR、SSM Document／Association、CloudWatch Logs、SNS、Secrets Manager、S3 artifact、GitHub 部署角色或 AWS 部署 workflow。
3. D1 機型：t4g.small 加 4 GiB swap；建置或運行 OOM 時改 t4g.medium。
4. D2 研究機：研究機 `i-00a653885562dc4aa` 只建立 ai-quant-lab 的帳號 `aiql-research` 與目錄 `/opt/ai-quant-lab-research`，規則見 `docs/operations/paper-host.md`「共用研究機」。ai-quant-lab 實際在研究機跑研究另提方案。
5. D3 AWS 資源由 Owner 在 CloudFormation 主控台建立；Agent 不取得建立 stack 的權限。
6. D4 告警維持主機 spool 與 journald，不推播。

## 效果

- Paper 與 Live 權限不變。主機換位置不是交易權限；恢復 Paper 仍要活動 Release 與 Paper 入場檢查（`paper-ops`），第一份 daily Context 照 `paper-host.md` 由 Owner 核准。
- Runtime、Risk、Broker、Execution 與 Paper 控制程式碼不變；`guard.py` 不變。
- 台灣 IP：上線前核對出口 IP 等於 Elastic IP、國別 TW，並以 `validate-shioaji` 為最終判定；不通過就不啟動 Paper。

## 明確不包含

Live 的任何工作；Risk 上限、策略名單或 Investment Mandate 變更；告警推播；Dashboard 對外公開（只用 Session Manager port forwarding）；Agent 直接操作主機或 AWS 寫入權限；ai-quant-lab 在研究機上實際跑研究；crypto-quant-lab 任何資源的變更。

## 第一份 daily Context（2026-10-27）

Owner 在專案對話的決定卡選「10/28 起到 12/31」。範圍沿用 `2026-09-23-portfolio-runtime-paper-activation.md` 與既有 Context 欄位（TMF 日盤、最多 1 口、計畫損失上限 TWD 4,000、Simulation、`live_effect: none`），只有效期是本次決定。

- Context：`workspace/context/paper-aws-host-20261027-daily-context.json`，Release `paper-aws-host-20261027-b90f9996`，exact image `sha256:5dc402b476a7d74c3073e0907c18da9663532e6b83bed8dfeb9d3021c74d0ea3`（Owner 在 EC2 以 `b90f999` 乾淨 checkout 建置，linux/arm64），效期 `2026-10-28T00:00:00+08:00` 至 `2026-12-31T23:59:59+08:00`。
- Roster：`workspace/context/paper-aws-host-20261027-roster.json`，由同一 commit 的 `quant-cloud-runtime paper-day roster-preview` 在空的 Development SQLite 上產生，三個 provisional 日盤策略（官股支撐反彈 0.1.0、類股相對 0.1.1、借券費率反彈 0.1.0）。`tmf-foreign-options-agreement-only@0.1.0` 以 `paper_admission_unavailable` 排除：它需要的 Paper 觀察證據在已撤除的 AWS SQLite，未匯出（`UNKNOWN`），不補造。主機上同一份 bytes 放在 Context 引用的 `workspace/automation/runtime-control/rosters/paper-aws-host-20261027-b90f9996.json`。
- `roster-check` 以這份 Context 與 image 核對通過（3 個策略）；`prepare-daily`／`migrate-daily` 的綁定驗證仍是 `not_observed`。

## 狀態

Stack 建立、主機安裝、Shioaji 驗證與第一個交易日都是 `not_observed`。
