---
decision_schema_version: 1
decision_id: agent-host-commands-20261028
date: 2026-10-28
owner: Repository Owner
status: approved_for_agent_host_commands
decision_source: On 2026-10-28 the Owner said in the project thread "我不想一直透過我來操作AWS 我給你權限" (18:46 Taipei), picked "再加上日常換版" on the command-scope decision card and replied "核准" to the plan-change proposal workspace/plans/2026-10-28-agent-host-commands.md (21:59 Taipei).
supersedes_in_part: aws-paper-host-20261027
authority_effect: no_change_to_paper_or_live_authority
investment_decision: false
risk_approval: false
execution_authorization: false
live_effect: none
---

# Agent 透過白名單指令單操作 Paper 主機

## Owner 決定（2026-10-28）

1. Agent 可經 AWS 連接器（IAM 使用者 `ai-quant-lab-codex-development`）對 Paper 主機 `i-07dbc937878f3c26a` 執行 `aiql-agent-paper` 的固定子指令。這取代 `2026-10-27-aws-paper-host.md` 第 2 項與「明確不包含」中「不恢復 SSM Document」及「Agent 直接操作主機」兩點；10/27 其餘決定不變。
2. 唯一入口是 `deploy/aws-host/template.yaml` 的 SSM Command Document `ai-quant-lab-agent-paper-ops`。白名單：
   - 查詢與研究：`status`、`recovery-status`、`timeline`、`verify-runtime`、`run-tool`（Development container）。
   - 降低風險：`deactivate`、`safe-close`。
   - 日常維運與換版：`heal`、`acknowledge-alerts <告警檔名>`、`prepare-daily`、`migrate-daily`、`release`、`update-selector`。
   參數只接受 `[A-Za-z0-9_.:/=-]`，無法跳出引號或接其他指令。
3. 權限由該使用者既有的 permissions boundary（stack `ai-quant-lab-codex-development-access`，2026-10-18 決定的四道底線）控制：Floor 1 原本對所有主機拒絕 `ssm:SendCommand`，改為只放行「這份 Document＋這台主機」，其他 Document（含 `AWS-RunShellScript`）與其他主機（含 crypto 主機、研究機）照舊拒絕；Session Manager、Instance Connect、Automation、Association、修改 Document 與 IAM 寫入維持拒絕；另拒絕該使用者自建同名 Document（`Floor1DenyAllowlistDocumentCreation`），並把 stack `ai-quant-lab-paper-host` 對它設為唯讀（2026-10-28 核對：該 stack 與主 stack 都沒有 CloudFormation 服務角色）。該 stack 的範本以 `deploy/aws-access/codex-development-access.yaml` 回到 Repo（取代 10/27 方案「不恢復 `codex-development-access.yaml`」），內容與 AWS 上部署的版本相同，只改這一處。
   - 這道邊界只約束該 IAM 使用者。AWS 連接器必須以該 IAM 使用者登入；以 root 或其他管理員身分登入時，白名單之外的事都擋不住，Agent 發現時停用連接器上的主機指令並請 Owner 改登入。
4. 換版類指令（`prepare-daily`、`migrate-daily`、`release`、`update-selector`）只執行 Owner 已核准的那次換版（Paper 切換仍走 `plan-change`／`paper-ops`）；Agent 是代替 Owner 在主機按下指令，不取得新的 Paper 權限。Owner 知道一般 `migrate-daily <release-id>` 會啟用完整交易 timer set（不看先前是否暫停），也就是 Agent 能恢復暫停中的 Paper 交易；決定卡的選項說明即「你核准換版後我自己在主機執行」。這項核准只由對話約束，主機與 Document 不檢查，所以 Agent 只在 Owner 於對話中核准該次換版後才送，並在回報第一句寫明。
5. `acknowledge-alerts` 只能帶單一告警檔名，不能一次確認全部；Agent 回報時列出確認了哪一筆、為什麼。
6. `deactivate` 會留下 Recovery Gate；清除 Gate 的 complete-recovery 可由 Agent 經指令單執行，條件是 recovery-status 顯示 0 部位、0 活動／未知委託且對帳成功；執行後在對話回報原因與結果。
7. 永不進白名單：`stage-live`、`refresh-secrets`、`install-host-broker`、`bootstrap*`、`portfolio-recover`、`recover-release`、`validate-shioaji`、`start`、`switch-paper`，以及任何讀 `/etc/aiql/secrets` 或 `/run/aiql-secrets` 的方式。白名單要再擴大，另開方案由 Owner 核准。
8. Stack 更新由 Owner 在 CloudFormation 主控台執行（10/27 D3 不變）。

## 效果

- Paper 與 Live 權限不變。`deactivate`、`safe-close` 是降低風險的動作，不等待任何流程；Agent 執行時在對話回報原因與結果。委託狀態不明時只做 `status`／`recovery-status`，不重送。
- 主機上的 `aiql-agent-paper`、Runtime、Risk、Broker、Execution 與 `guard.py` 不變。
- 每次執行都留在 Systems Manager → Run Command 紀錄。

## 已知風險（未在本變更解決）

- 2026-10-28 核對：AWS 連接器當時以帳號 root 登入（`GetCallerIdentity` 為 `arn:aws:iam::681311246911:root`），不是該 IAM 使用者。改登入前，任何 IAM 邊界都不約束連接器。
- 既有缺口（不是本變更造成）：邊界允許 `ec2:CreateVolume`、`AttachVolume` 與 `RunInstances`，理論上能把每日快照掛到另一台機器讀到秘密檔。追蹤於 issue #168。
- `run-tool` 的 Development container 環境有 FinMind token；目前沒找到會回顯它的工具路徑，但輸出會留在 Run Command 紀錄。追蹤於 issue #167。
- `argument` 長度只受 SSM 參數大小限制（SSM 以 Go regexp 編譯 `allowedPattern`，不接受超過 1000 的重複次數，所以不在 pattern 設上限）；送不出去的過長請求改由 Owner 在主機執行。

## 狀態

2026-10-29（台北時間）實際觀察：

- 09:28 Owner 更新 `ai-quant-lab-paper-host`（`UPDATE_COMPLETE`），Document `ai-quant-lab-agent-paper-ops` 為 Active；主機 LaunchTime 仍是 2026-10-27，沒有重開或替換。第一次更新因 `allowedPattern` 的 `{0,8192}` 不是合法 Go regexp 而 `CREATE_FAILED` 並自動回滾，PR #171 修正。
- 09:31 Owner 更新 `ai-quant-lab-codex-development-access`（`UPDATE_COMPLETE`）。`iam:SimulatePrincipalPolicy`（該使用者）：這份 Document＋Paper 主機 allowed；`AWS-RunShellScript`＋Paper 主機 explicitDeny；這份 Document＋crypto 主機 explicitDeny；`ssm:CreateDocument`（同名）與 `ssm:StartSession` explicitDeny。
- 連接器身分 `arn:aws:iam::681311246911:user/ai-quant-lab-codex-development`。
- 09:33 Agent 經 Document 執行 `status`：Run Command `Success`、exit 0，取回結果 JSON（Paper container healthy、Live skeleton stopped、Host Broker active、零部位零委託）。
