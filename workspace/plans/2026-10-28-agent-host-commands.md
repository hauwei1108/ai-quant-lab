# 方案：讓 Agent 透過白名單直接在 Paper 主機執行指令

狀態：**已核准**（Owner 2026-10-28 在專案對話回「核准」，決定卡選「再加上日常換版」），決定記在 `workspace/decisions/2026-10-28-agent-host-commands.md`。本檔不授予任何 Paper／Live、Risk 或部署權限。

## 1. 目標與完成條件

一句話目標：Owner 不必再貼主機指令，Agent 能自己在 Paper 主機查狀態、跑 Development 回測、緊急停止與執行 Owner 已核准的日常換版，而且碰不到秘密、shell 或 Live。

可觀察的完成條件：

1. Decision、範本、文件與測試進 `main`，CI 全綠。
2. Owner 更新 stack `ai-quant-lab-paper-host` 成功（`UPDATE_COMPLETE`），主機沒有被替換或重開機。
3. Agent 經連接器以 Document 執行 `status` 成功並取回結果 JSON。
4. Agent 嘗試 `AWS-RunShellScript` 與 Session Manager 登入這台主機時被 AWS 拒絕（IAM 模擬或實際呼叫）。

## 2. 現況

| 事實 | 來源 |
| --- | --- |
| 主機只掛 `AmazonSSMManagedInstanceCore`，SSM Agent 已可接收 Run Command | `deploy/aws-host/template.yaml` |
| 10/27 決定排除 SSM Document 與 Agent 直接操作主機 | `workspace/decisions/2026-10-27-aws-paper-host.md` |
| `guard.py` 擋 CLI 的 `aws ssm send-command`／`start-session`；連接器的 `run_script` 只做秘密掃描 | `.claude/hooks/guard.py` `check_aws` |
| 各子指令的參數數量：`status`、`recovery-status`、`deactivate`、`safe-close` 無參數；`timeline`、`verify-runtime`、`run-tool` 一個 | `internal/papercontrol/execute.go` |
| 連接器 2026-10-28 以帳號 root 登入；IAM 使用者 `ai-quant-lab-codex-development` 的 boundary 對所有主機拒絕 `ssm:SendCommand` | `sts:GetCallerIdentity`、`iam:GetPolicyVersion`（唯讀） |

## 3. 設計

- **SSM Command Document** `ai-quant-lab-agent-paper-ops`：參數 `action`（固定清單：`status`、`recovery-status`、`timeline`、`verify-runtime`、`run-tool`、`deactivate`、`safe-close`、`heal`、`acknowledge-alerts`、`prepare-daily`、`migrate-daily`、`release`、`update-selector`）與 `argument`（`^[A-Za-z0-9_.:/=-]{0,8192}$`），腳本再依子指令檢查參數有無，然後 `exec /usr/local/bin/aiql-agent-paper`。
- **IAM**：連接器使用者 `ai-quant-lab-codex-development` 已有 permissions boundary（stack `ai-quant-lab-codex-development-access`），它對所有主機拒絕 `ssm:SendCommand`。改成只放行這份 Document＋這台主機（`deploy/aws-access/codex-development-access.yaml`，Sid `Floor1DenyHostCommandsOutsideAllowlist`）。原本規劃另掛一份 managed policy，查證後發現邊界的 explicit deny 會蓋過它，所以改為修改邊界本身；效果更嚴格（其他 Document 與其他主機一律拒絕）。
- **為什麼不用 Remote Control**：要 Owner 的電腦開著，而且用的是 Owner 本機的管理員憑證，範圍比白名單大。
- **為什麼不直接給 `AWS-RunShellScript`**：那等於 root shell，能讀 `/etc/aiql/secrets`，違反秘密規則。

### 已知限制

- 2026-10-28 核對時連接器是以帳號 root 登入，任何 IAM 邊界都不約束它。必須改以 `ai-quant-lab-codex-development` 登入（它有主控台密碼）。
- Run Command 回傳 stdout 上限約 24,000 字元；`status` 的結果 JSON 在最後一行，超過時以 `timeline` 分頁或請 Owner 在主機看完整輸出。

## 4. Owner 要做的事

1. 合併本 PR。
2. AWS 主控台（ap-east-2）→ CloudFormation → `ai-quant-lab-paper-host` → Update → Replace existing template → 上傳 `deploy/aws-host/template.yaml` → 參數保留 → 勾選確認 → Change set 只有新增 `AgentPaperOpsDocument` → Submit。
3. 同樣更新 `ai-quant-lab-codex-development-access`，上傳 `deploy/aws-access/codex-development-access.yaml`，新參數 `PaperHostInstanceId` 用預設 → Change set 只有修改 `CodexDevelopmentBoundary` → Submit。
4. AWS 連接器登出 root，改以 IAM 使用者 `ai-quant-lab-codex-development` 登入。

## 5. 不做

`switch-paper`、`select-strategy`、`recover-release`、`review-enable` 等其他改變狀態的指令進白名單、告警推播、改 `guard.py`、crypto 專案資源。
