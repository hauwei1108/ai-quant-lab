# 全自動主 Stack 變更 workflow

本決定實作 `workspace/decisions/2026-10-18-aws-access-and-infrastructure-automation.md`「全自動基礎設施變更（待實作）」一節，並取代該節「尚未實作、一律 fail closed」的部分，範圍是主 Stack `ai-quant-lab` 的 change set。該決定的其他內容不變。

## Owner 決定（2026-10-19，Claude Code session）

1. **範圍：** Owner 表示「我要放權給替我操作aws」，並核准方案：主 Stack 的 change set 全自動執行，不需人工 Approve，IAM 變更也包含在內。基礎設施變更一律走 PR → `main` → workflow。
2. **刪除與取代：** 被問到「刪除或換掉存資料的資源、或換掉 Paper 主機」要擋下還是放行時，Owner 選擇「全部放行」。Owner 已知悉並接受：一次錯誤的 template 可能永久刪除 SQLite 營運紀錄，或在主機有部位時換掉主機。
3. **Console 只按一次：** Owner 在 AWS Console 執行一次 `ai-quant-lab-infrastructure-automation` 的建立 change set。
4. **寫入方式：** auto 模式的權限審查擋下 Agent 寫入身分範本與檢查程式，Owner 依 Agent 提供的內容自行寫入，Agent 讀回確認內容一致。Owner 隨後要求完全授權，其餘檔案由 Agent 在 acceptEdits 模式寫入。

## 實作

- **Workflow：** `.github/workflows/infrastructure-change-set.yml`，只有 Owner 在 `main` dispatch，而且 commit 必須仍是 `main` 最新版。
  - 建置與測試在沒有 OIDC 權限的 job 執行。
  - `dry-run` 建立、解析後刪除 change set；`execute` 以 `--disable-rollback` 執行。
  - 有換 Host bundle 時，`execute` 只安裝同一 commit 建置的 bundle，並以 `status` 驗證主機 SHA。
- **身分：** Stack `ai-quant-lab-infrastructure-automation`（`deploy/aws/infrastructure-automation.yaml`）。
  - GitHub OIDC Role 只能以 CloudFormation 執行身分對主 Stack 跑 `gh-infra-*` change set，並放置以 SHA 命名的 template 與 bundle。Trust 在 AWS 端綁定 Repository／Owner ID、`refs/heads/main`、environment、workflow 檔與 Owner 的 `actor_id`。
  - CloudFormation 執行身分預設允許，以 explicit deny 保留底線：
    - 秘密值與直接控制主機；
    - 永久身分、提權，以及主 Stack `ai-quant-lab-*` 以外的身分；
    - 本 Stack、開發用憑證與其邊界；
    - Live 文件與 Live Promotion Role；
    - 對外公開；
    - 刪除主 Stack。
  - 執行身分另有兩條 IAM 層限制：Role 只能交給 EC2 與 DLM；只能掛允許清單內的 AWS managed policy（`AmazonSSMManagedInstanceCore`、`AWSDataLifecycleManagerServiceRole`）與主 Stack 自己的 policy。
  - 開發用憑證新增一條禁止：只能讀取主 Stack 與本 Stack。原因是掛上 service role 的 Stack 會把 role 借給任何能操作它的人。開發用憑證原有的 4 條底線不變。
- **檢查程式：** `deploy/aws/infrastructure-change-set.py`。拒絕的情況：
  - Live 資源或內容；
  - IAM Role 信任 GitHub 卻不是 `runtime-release`／`cloud-operations`，或信任任意帳號與其他服務；
  - IAM User、Access Key、群組與 SAML；
  - 身分被授予 `*`、`iam`／`sts`／Organizations／CloudFormation 等權限，以「排除法」授權，或掛允許清單外的 managed policy；
  - 讀秘密值的權限不在 `RuntimeInstanceRole`，或送 SSM 指令的權限不在 `GitHubDeployRole`／`GitHubOperationsRole`；SSM Session、Parameter 值、KMS 解密與 bucket policy 權限一律拒絕；
  - Import、巢狀 Stack、drift 還原；
  - 殘留的成對 Upgrade 請求；
  - 參數與請求不符；
  - change set 不是這次 run 建立的那一個。

  刪除、取代與會影響 Paper 主機的列會在 summary 標出。
- **殘餘風險（Owner 已知悉）：** 從 `main` 進到 Paper 主機的程式以 root 執行，可以讀到主機上的券商秘密，也能執行主機指令（包括 `stage-live`）。這些程式包括：
  - Host bundle；
  - SSM association 的指令；
  - EC2 user data。

  這是部署本身的性質，與先前由 Owner 在 Console 執行時相同，權限設計擋不住。守住它的是兩件事：只有合併到 `main` 的內容會被安裝，以及 dispatch 時 guard 的確認。檢查程式對 Live 字樣的比對只是額外提醒，不是 Live 的邊界。
- **Paper：** Host 安裝程式仍要求 Paper 已暫停且閒置。影響主機的變更執行前，依 `paper-ops` 讓 Paper 暫停且空手，並在同任務恢復。
- **操作：** Agent dispatch 時 guard 詢問（ASK）。一次性操作見 `workspace/plans/2026-10-19-infrastructure-automation-runbook.md`。

## 不包含

- 開發用憑證所在的 `ai-quant-lab-codex-development-access` Stack，以及本 Stack 的變更：仍由 Owner 在 Console 執行。
- Stack Policy 與終止保護：不經 change set，本 workflow 不處理。
- Paper 執行中的成對 Upgrade：參數可以傳，但流程與時機仍依 `paper-ops`。
- 本決定不授予 Paper、Live、Risk、Broker 或 Execution 權限：`transaction_authority=false`、`live_effect=none`。Live promotion 仍只由 Owner 親自操作。
