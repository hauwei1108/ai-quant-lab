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
| 連接器的 IAM 身分與現有權限 | `UNKNOWN`：連接器登入過期，重新登入後唯讀核對 |

## 3. 設計

- **SSM Command Document** `ai-quant-lab-agent-paper-ops`：參數 `action`（固定清單：`status`、`recovery-status`、`timeline`、`verify-runtime`、`run-tool`、`deactivate`、`safe-close`、`heal`、`acknowledge-alerts`、`prepare-daily`、`migrate-daily`、`release`、`update-selector`）與 `argument`（`^[A-Za-z0-9_.:/=-]{0,8192}$`），腳本再依子指令檢查參數有無，然後 `exec /usr/local/bin/aiql-agent-paper`。
- **IAM managed policy** `ai-quant-lab-agent-paper-ops`，用範本參數 `AgentUserName` 掛到連接器的 IAM 使用者：允許 SendCommand（這份 Document＋這台主機）與讀結果；拒絕 Session Manager／Instance Connect、修改 Document、改自己的權限。
- **為什麼不用 Remote Control**：要 Owner 的電腦開著，而且用的是 Owner 本機的管理員憑證，範圍比白名單大。
- **為什麼不直接給 `AWS-RunShellScript`**：那等於 root shell，能讀 `/etc/aiql/secrets`，違反秘密規則。

### 已知限制

- 若連接器的 IAM 使用者本來就有廣泛 SSM 權限（例如 `AmazonSSMFullAccess`），只加 Allow 擋不住它用 `AWS-RunShellScript` 碰這台主機。IAM 無法只對單一主機寫「除了這份 Document 都拒絕」而不影響其他主機（crypto 專案可能用同一使用者）。連接器重新登入後先唯讀模擬；若真有這個缺口，另提「拒絕所有其他 Document」或「改用專屬 IAM 使用者」的選項給 Owner。
- Run Command 回傳 stdout 上限約 24,000 字元；`status` 的結果 JSON 在最後一行，超過時以 `timeline` 分頁或請 Owner 在主機看完整輸出。

## 4. Owner 要做的事

1. 合併本 PR。
2. 重新登入 AWS 連接器。
3. AWS 主控台（ap-east-2）→ CloudFormation → `ai-quant-lab-paper-host` → Update → Replace existing template → 上傳新的 `deploy/aws-host/template.yaml` → 參數全部保留（新參數 `AgentUserName` 用預設）→ 勾選 IAM 確認 → 先看 Change set 只有新增 `AgentPaperOpsDocument` 與 `AgentPaperOpsPolicy` 兩項 → Submit。

## 5. 不做

`switch-paper`、`select-strategy`、`recover-release`、`review-enable` 等其他改變狀態的指令進白名單、告警推播、改 `guard.py`、crypto 專案資源。
