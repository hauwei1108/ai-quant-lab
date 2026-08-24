---
name: deploy-ai-quant-lab-cloud-runtime
description: 安全建置、掃描、驗證、按需發布與失敗回復 AI Quant Lab 的 AWS Linux ARM64 Hybrid Runtime。用於 GitHub Actions／OIDC／ECR／SSM、有界 Codex 開發憑證、短期 AWS SSO、Shioaji Host Broker、CloudWatch、SNS 與 cloud-only Runtime 控制；不得用此 Skill 解鎖 Paper／Live。
---

# Deploy AI Quant Lab Cloud Runtime

本專案沒有本機 Runtime 控制或 Windows 相容路徑。Runtime 發布與操作走明確觸發的 GitHub OIDC 與固定 SSM Document；一般有界 CloudFormation 開發可使用專用 Codex development profile，高權限或超出白名單的基礎設施變更仍使用短期 AWS SSO。兩者都必須建立、檢查並執行 change set。

## 先讀取

- `AGENTS.md`
- `rules/platform-development-verification-stages.md`
- `rules/decision-change-control.md`
- `rules/version-control.md`
- `workspace/decisions/2026-08-24-bounded-codex-development-aws-access.md`
- `workspace/decisions/2026-08-11-aws-host-native-shioaji-broker.md`
- `docs/operations/aws-cloud-runtime.md`
- `deploy/aws/template.yaml`
- `deploy/container/Dockerfile`
- `.github/workflows/cloud-runtime.yml`
- `.github/workflows/cloud-operations.yml`

## 不可突破的邊界

- 只發布 ECR immutable exact digest，不使用 `latest` 或可移動 tag。
- GitHub 只用 OIDC 短期身分；不得設定長期 AWS Key。唯一長期例外是 Decision 批准的 `ai-quant-lab-codex-development`，它必須由 `deploy/aws/codex-development-access.yaml` 同時限制 grant 與 permissions boundary，並以 Windows Credential Manager／DPAPI 加 `credential_process` 保存。
- 專用 Codex development 身分不得讀取 Secret 值、管理 IAM／Access Key、AssumeRole、呼叫 SSM SendCommand／StartSession、操作 Paper／Live／Broker／Risk／Execution 或任意 Shell；白名單外變更 fail closed，不得臨時擴權。
- 保持 `transaction_authority=false`、`live_effect=none`。Image 發布不是 Paper／Live、Risk、Broker 或 Execution 批准。
- Development 不得取得 Shioaji Secrets 或 Broker Socket。
- Shioaji 候選驗證固定 production read-only、`subscribe_trade=false`、無 CA、無委託；只能走已登錄 Tool。
- Container、Host Gateway 與 wheelhouse 必須來自同一 exact digest。
- ARM64 child image 的 Critical 或 High finding 非零時停止發布。
- Release 失敗必須保持舊版；若已切換則自動回復。回復不健康時停止 Operational 與 Host Broker、建立 Reconciliation Gate 並由 SNS／CloudWatch 告警。

## 修改與驗證

先更新相容性測試，再修改 Workflow、CloudFormation、Host control、Dockerfile、Adapter、文件與 Decision。至少執行：

- 受影響的 Go、Python、Broker／Market／Cloud 單元與契約測試。
- CloudFormation／YAML parse、Host Shell 靜態檢查、`git diff --check`。
- 窄範圍 Secret scan；只查變數名稱與禁止格式，不讀取 Secret 值。
- 確認 Repository 不含 Windows Runtime、`scripts/cloud.ps1`、`.env`、本機資料庫、log 或 export。

## 發布流程

1. 在可驗證批次邊界 commit 並 push 候選分支；確認 CI 測試通過。
2. 合併至 `main` 後，只有在任務明確需要發布時才 dispatch `.github/workflows/cloud-runtime.yml`；Workflow 建置 ARM64 image、掃描 child digest 並呼叫固定 `RuntimeReleaseDocument`。一般 push 不發布。
3. AWS Host 依序做真實 Shioaji 唯讀驗證、Development health、Operational exact-digest health。
4. 成功時確認 Development stopped、Operational healthy、Host Broker socket local、兩側 digest 一致、兩個 Alarm 正常。
5. 失敗時確認 Workflow 為 failed，舊 Operational exact digest 仍 healthy；若 rollback 失敗，確認 Operational stopped、Recovery Gate 存在、Alarm／SNS 已觸發。

任何結果都不得宣稱 Paper 或 Live 已啟用。第一次 Live、提高硬風險上限或重大異常後重啟仍須本人批准。

## 雲端操作

狀態、日誌、資料同步、Development Tool、Host Tool 與 export 優先 dispatch `.github/workflows/cloud-operations.yml`。輸入必須符合固定 SSM 參數與 Tool JSON 契約；不得新增自由格式 Shell escape hatch。CloudFormation 一律使用 change set；一般白名單內開發使用 `ai-quant-lab-codex-development`，IAM、Secret、SSM remote control、Stack 保護或其他高權限變更使用短期 AWS SSO 與精確 Owner 決定。

## 完成回報

回報 commit、workflow run、image index／ARM64 child digest、scan counts、Shioaji read-only 結果、Operational／Development、Alarm、`transaction_authority`／`live_effect`、rollback 狀態與 blocker。有使用專用開發憑證時只回報 profile／身分驗證與 allow／deny 結果，永不回報 Access Key 值。移除暫存物並確認工作樹乾淨。
