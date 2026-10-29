---
decision_schema_version: 1
decision_id: agent-host-deploy-20261029
date: 2026-10-29
owner: Repository Owner
status: approved_for_agent_host_deploy
decision_source: On 2026-10-29 the Owner said in the project chat "現在aws的操作 你應該自己處理了" (09:53 Taipei) and picked "核准，全部照方案" on the decision card for workspace/plans/2026-10-29-agent-host-deploy.md (10:31 Taipei).
extends: agent-host-commands-20261028
authority_effect: no_change_to_paper_or_live_authority
investment_decision: false
risk_approval: false
execution_authorization: false
live_effect: none
---

# Agent 經白名單建置、安裝控制包與解除策略停用

## Owner 決定（2026-10-29）

1. 指令單 `ai-quant-lab-agent-paper-ops` 加入：
   - `review-enable <release-id>`；
   - `resume-strategy <策略>/<版本>`；
   - 交給 `/usr/local/bin/aiql-agent-deploy`（`deploy/host/aiql-agent-deploy`，隨 Host 控制包安裝）的 `build-release`、`install-control`、`upgrade-paired`、`upgrade-paired-recover`。
   這擴大 `2026-10-28-agent-host-commands.md` 第 2 項的白名單；該決定第 7 項的「永不進白名單」清單不變。
2. `build-release` 只建 `origin/main` 上、且包含上一次建置 commit 的 commit；平日只在台北時間 14:30–05:59 開始；建置輸出只留在主機 root 0600 的 log，Run Command 只回傳結果 JSON。`install-control`、`upgrade-paired` 只安裝 `build-release` 自己建出且 sha256 核對相符的控制包；同一時間只跑一個建置或安裝。
3. `install-control`、`upgrade-paired`（以及既有的換版類指令）只執行 Owner 在對話中核准的那一次換版。
4. `resume-strategy` 解除自動停用的保護：每次由 Owner 在對話中點名哪個策略與版本，Agent 不自行判斷要不要解除。
5. IAM 邊界不變。Stack 更新與第一次安裝含 `aiql-agent-deploy` 的控制包由 Owner 執行；之後由 Agent 經指令單執行。

## 已知風險

- 能合併到 `main` 就等於能讓主機以 root 執行該 commit 的建置程式。目前由 Owner 合併所有 PR；建議 `main` 開分支保護要求 Owner 審核（尚未確認是否已開）。
- 第 3、4 項的核准只由對話約束，主機不檢查。
- `.claude/rules/deploy-ci.md` 仍寫 Agent 碰不到主機；Agent 不能修改 `.claude/` 規則，待 Owner 更新。

## 狀態

已核准；實作 PR #177。尚待：合併、Owner 更新 stack、Owner 第一次安裝含 `aiql-agent-deploy` 的控制包。
