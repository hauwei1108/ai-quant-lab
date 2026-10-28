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
3. 同一範本的 IAM managed policy 掛在該使用者：只允許對這台主機送這份 Document 並讀結果；拒絕這台主機的 Session Manager 與 EC2 Instance Connect、修改這份 Document、改自己的 IAM 權限。
4. 換版類指令（`prepare-daily`、`migrate-daily`、`release`、`update-selector`）只執行 Owner 已核准的那次換版（Paper 切換仍走 `plan-change`／`paper-ops`）；Agent 是代替 Owner 在主機按下指令，不取得新的 Paper 權限。Owner 知道一般 `migrate-daily <release-id>` 會啟用完整交易 timer set（不看先前是否暫停），也就是 Agent 能恢復暫停中的 Paper 交易；決定卡的選項說明即「你核准換版後我自己在主機執行」。這項核准只由對話約束，主機與 Document 不檢查，所以 Agent 只在 Owner 於對話中核准該次換版後才送，並在回報第一句寫明。
5. `acknowledge-alerts` 只能帶單一告警檔名，不能一次確認全部；Agent 回報時列出確認了哪一筆、為什麼。
6. `deactivate` 會留下 Recovery Gate；清除 Gate 的 `complete-recovery` 只由 Owner 在主機執行。
7. 永不進白名單：`stage-live`、`refresh-secrets`、`install-host-broker`、`bootstrap*`、`complete-recovery`、`portfolio-recover`、`recover-release`、`validate-shioaji`、`start`、`switch-paper`，以及任何讀 `/etc/aiql/secrets` 或 `/run/aiql-secrets` 的方式。白名單要再擴大，另開方案由 Owner 核准。
8. Stack 更新由 Owner 在 CloudFormation 主控台執行（10/27 D3 不變）。

## 效果

- Paper 與 Live 權限不變。`deactivate`、`safe-close` 是降低風險的動作，不等待任何流程；Agent 執行時在對話回報原因與結果。委託狀態不明時只做 `status`／`recovery-status`，不重送。
- 主機上的 `aiql-agent-paper`、Runtime、Risk、Broker、Execution 與 `guard.py` 不變。
- 每次執行都留在 Systems Manager → Run Command 紀錄。

## 已知風險（未在本變更解決）

- 若連接器的 IAM 使用者本來就有廣泛的 SSM、EC2 或 IAM 權限，這份 policy 不是排他的：其他 Document、Automation、快照掛載或另建身分都能繞過白名單。Stack 更新前先以 IAM 模擬核對；有缺口時另由 Owner 選「改用專屬 IAM 身分」或「全帳號拒絕其他 Document」。
- `run-tool` 的 Development container 環境有 FinMind token；目前沒找到會回顯它的工具路徑，但輸出會留在 Run Command 紀錄。追蹤於 issue #167。
- `argument` 上限 8,192 字元；更長的 `update-selector` 請求送不出去，改由 Owner 在主機執行。

## 狀態

Stack 更新、IAM 生效與第一次經 Document 執行 `status` 都是 `not_observed`。連接器身分是否就是該 IAM 使用者、它現有的 SSM 權限是否已能用 `AWS-RunShellScript` 碰到這台主機：`UNKNOWN`，連接器重新登入後以唯讀 IAM 模擬核對。
