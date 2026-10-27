---
decision_schema_version: 1
decision_id: aws-decommission-and-local-paper-20261022
date: 2026-10-22
owner: Repository Owner
status: approved_for_local_paper_refactor
decision_source: Owner approved the plan-change proposal "B8 本機版" in plan mode on 2026-10-22, after saying in the Claude Code session on 2026-10-21 that after the refactor the project should be taken off AWS, Paper should later run on the Owner's own machine and the AWS resources be kept for a crypto project; on 2026-10-22 the Owner said the AWS services this project used had already been taken down by the Owner, the refactor must continue, and the Owner will run Paper locally later.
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

## 核准範圍（2026-10-22，plan-change「B8 本機版」在 plan mode 核准）

取代原架構 review 修正方案的 B8（Go 單一控制者，AWS 版）。目標：在沒有任何 AWS 服務的 Linux 主機（WSL2 或 Linux，amd64 或 arm64）上，Owner 依文件可以從零安裝並啟動 Paper；交易安全不變式與 Go 控制面語意不變；AWS 專用程式、workflow、skill、文件依「取代即刪除」移除。Owner 核准即確認下列選擇：

1. 平台：Linux + systemd + Docker，支援 linux/amd64 與 linux/arm64；不做原生 Windows。
2. Broker 相依：Shioaji 1.7.3（wheel 只在已撤除的 ECR 映像）→ 1.7.7（PyPI），wheelhouse 建置時下載並以 `deploy/host-broker/wheelhouse-<arch>.sha256` 鎖定；Owner 本機以模擬帳戶 `validate-shioaji` 通過前 Broker 視為不可用。
3. 秘密：Owner 放檔於主機 `/etc/aiql/secrets/`（目錄 root 0700、檔 0400）；開機由 Go `refresh-secrets` 複製到 tmpfs `/run/aiql-secrets`，讀者不變；OpenAI key 由 Go 讀檔經 stdin 餵 proxy，不落地；缺檔時該能力 fail closed。不建立、不讀取 `.env`；Agent 不讀秘密值。
4. 映像身分：本機建置，身分用 image ID `sha256:<64hex>`；ECR 形式刪除。
5. 容器 log：`--log-driver journald`；CloudWatch Logs 上傳器與 units 刪除。
6. 告警：SNS → 去識別 JSON spool（`/var/lib/aiql-host/alerts/`）+ journald，容器在跑時另記 SQLite receipt `local_recorded`；對外推播另案。Investment Mandate 2.0.2 不改版。
7. 遠端入口：SSM Document → Owner 在主機以 root 執行 `aiql-agent-paper <action>`；`aiql-host`／`aiql-paper-tools` 搬進 Go 後刪除。
8. 從零安裝：新 Go 命令 `aiql-agent-paper bootstrap`（使用者／群組、目錄、Host Broker、Paper 容器與 Live skeleton、pointers；交易 timers 維持 disabled）；第一份 daily Context 以 Repo 版本化檔案加本決策為核准來源。
9. Trial：SSM lineage 與 S3 結果改為 Go 本機產生、SHA 綁定的 `verification.json`。
10. 刪除：`deploy/aws/*`、AWS workflow（含 `live-runtime-promotion.yml`；Live 仍關閉，未來 Live 路徑是新的 Owner 決定）、`paper-status`／`deploy` skill 重寫、AWS 操作文件改為本機文件、release 指標改 schema 2；`guard.py` 不改。
11. CI：真 systemd 測試保留；`repo-guard.yml` 加映像建置 job（amd64、不 push）。
12. 治理資料：`provisional_roster.go` 的證據種類 `aws_development` 改名 `development`，現有凍結證據照舊通過。

明確不包含：原生 Windows；Dashboard 對外公開；告警推播；Live 路徑；新策略研究；Investment Mandate 改版；`guard.py` 修改；AWS 帳號內殘留資源；Agent 經 `wsl.exe` 操作主機的權限。批次 L0–L8、估工（Agent 約 9.5–11 天）、驗證與 rollback 見核准的方案；Owner 的實際安裝、Shioaji 模擬登入與第一個交易日是 `not_observed`。
