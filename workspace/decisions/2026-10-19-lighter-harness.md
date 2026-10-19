# 輕量 Harness

Owner 於 2026-10-19 表示目前 harness 的邊界過嚴、拖慢開發，在提出的選項中選擇 A：保留交易安全與秘密的硬底線，移除只為保護 harness 檔案而存在的檢查，並把流程改成只有大變更才先提方案。

本決定只管互動式開發 Agent 的 harness。它不改 Runtime 程式、策略、商品、Session、硬風險上限、Broker 唯一出口、Paper／Live 權限、IAM 或 CI 的 `repo-guard.yml`。

## 修訂範圍

本決定修訂 `workspace/decisions/2026-10-18-claude-code-harness.md` 的：

- **決定 7（獨立檢查）**：改為下方「流程」一節。
- **決定 8（權限模式）**：settings 的 ask 規則不再包含修改安全規則檔；部署、改變 Paper 狀態與合併 PR 的 ask 不變。
- **保護檔案的部分**：該文件與 `.claude/rules/harness.md` 所述「harness 檔案與安全規則檔用編輯工具修改需確認、shell 寫入一律擋下」不再適用。

舊文件不修改，歷史以 Git 為準。

## `.claude/hooks/guard.py`（版本 2.0.0）

保留（硬拒絕或確認）：

- G0 降低風險快速通道，永遠放行，未變。
- G1 Broker／Risk 寫入路徑：`execution-submit`、`simulation-test-futures-order`、`risk authorize-execution`、shell 或 inline 程式碼直接使用 Shioaji SDK、未分類的 broker／risk 子命令。
- G3 秘密：秘密檔案讀取、環境與憑證庫傾印、Secrets Manager／SSM Parameter／KMS 讀取、`gh auth token`、`git credential`、帶 Token 的 HTTP 請求，以及 shell 命令與 MCP 輸入中的秘密樣式值或秘密環境變數值（原 G5 對命令文字的掃描併入 G3）。
- G4 AWS 身分：只能用開發用 profile；SSO 管理員與 default profile 一律拒絕；`~/.aws` 寫入與解壓到其上層目錄拒絕；AWS MCP 工具維持開放。
- G6 Live promotion 拒絕，部署與 Paper workflow dispatch、`gh pr merge` 維持 ask。
- G7 破壞性 git，以及 Repository 根目錄、`.git`、worktree 的刪除（含 inline 程式碼的樹狀刪除）。
- H（原 G8 中讓 hook 本身有效的部分）：停用 hook、`bypassPermissions`、`claude --bare`／`--safe-mode`／`--setting-sources`、`CLAUDE_CODE_SIMPLE` 類環境變數、`gh alias`、以編輯工具新增停用 hook 的設定，以及「過於複雜／無法解析」一律拒絕。
- reviewer 與 implementer 子 Agent 模式；reviewer 模式在 shell 仍完全唯讀，寫入目標解析機制因此保留。

移除（預設與 implementer 模式）：

- 原 G8 保護路徑：harness 檔案、四個安全規則檔、`.claude`／`.claude/rules`／`rules` 祖先目錄與 `.github/workflows` 的 shell 寫入、刪除、改名、tree-copy 與解壓；只為判定保護路徑存在的萬用字元、brace 與 `cd` 追蹤分支；8.3 短檔名的保護檔案拒絕。
- 原 G2：`workspace/execution|risk|broker` 寫入拒絕、Live 標記與 `simulation=False` 內容檢查。
- 原 G5：Write／Edit／NotebookEdit 內容的秘密樣式、下單 API、`import shioaji` 掃描。

不變：`.claude/hooks/commit_gate.py` 仍在 commit 與 push 時掃描 staged 內容中的秘密、下單 API 與 SDK import。

## `.claude/settings.json`

移除以下編輯 ask 規則：`CLAUDE.md`、`.claude/settings*.json`、`.claude/hooks/**`、`.claude/agents/**`、綁定 SHA 的 Paper 規則與 Risk／Broker 政策檔、`rules/security.md`、`rules/decision-change-control.md`、`.claude/rules/trading-safety-code.md`、`.claude/rules/paper-runtime.md`、`workspace/context/**`、`workspace/releases/**`、`.github/workflows/**`（`.claude/managed/**` 原本就不存在）。

保留：秘密、憑證、破壞性 git、Live promotion、Broker／Risk 寫入（含 `workspace/execution|risk|broker` 的 Edit deny）的全部 deny 規則；部署 dispatch 與 `gh pr merge` 的 ask；`.claude/launch.json`、terminal 與 `preview_start` 的 ask；全部 allow 規則、hook 註冊、model、effortLevel、env 與 `disableBypassPermissionsMode`。

## 流程

- 只有大變更先用 `plan-change` 提方案：新功能、架構或共享契約變更、部署或 Paper 切換、交易／Risk／Broker 行為改變、新研究批次。小修正、文件、測試與既有契約內的重構直接做。
- Risk、Broker、Execution、Reconciliation 或 Paper 控制的修改，回報完成前跑 `safety-reviewer` 子 Agent，以它作為獨立檢查（含有界 Paper 修復與完整 Operational Release）。
- 寫程式 session 以外的獨立審查（Owner 本人或 Owner 啟動的審查）只用於 Live 相關工作與 Go Paper 首次接手。
- 其他變更靠測試。

## Owner 接受的風險

- Agent 可以不經確認修改 guard、settings、子 Agent 與安全規則檔；把關改靠 Git diff、commit gate、CI 與 Owner 審閱 PR。
- 寫入 Broker／Risk 證據路徑、Live 標記或秘密樣式內容不再在寫入當下被 guard 擋下；Runtime 程式、settings 的 deny 規則、commit gate 與 IAM 仍是邊界。
