---
paths:
  - "**"
---

# 直接進 main 或走 PR

預設直接 push 到 `main`，不開 PR。只有碰到交易、Paper、部署與安全守門的變更才走 PR。目的是少開小 PR，不是放寬交易程式的檢查。Owner 於 2026-10-30 定下這條界線。

## 一定走 PR

一批變更只要有一個檔符合下列任一項，整批走 PR：

- Risk、Broker、Execution 與 Paper 程式：`.claude/rules/trading-safety-code.md`、`.claude/rules/paper-runtime.md` 的 `paths` 涵蓋的所有路徑（含 `cmd/**`、`internal/paper*/**`、`internal/agentpaper*/**`、`internal/runtime*/**`、`tools/broker|risk|portfolio|ops/**`）。
- 策略與 Runtime 政策：`rules/**`、`strategies/**`、`internal/strategy*/**`。
- Paper 綁定資料：`workspace/context/**`、`workspace/releases/**`、`workspace/automation/**`、`workspace/governance/**`。
- 部署與 CI：`deploy/**`（含 Dockerfile）、`.dockerignore`、`.github/**`、`scripts/release-scope.py`。
- 安全守門本身：`.claude/hooks/**`、`.claude/settings.json`、`.claude/agents/**`。
- 授予或擴大 Paper／Live 權限、提高資金或 Risk 上限、改 Broker、部署或排程的 Decision。

## 可直接進 main

上面以外都可以，例如文件（含 `docs/operations/`）、`workspace/` 的計畫、研究、log、工具缺口與一般 Decision 紀錄、`CLAUDE.md`、`.claude/rules`、`.claude/skills`、Dashboard 與前端、研究與回測工具、測試。

## 做法

1. Push 前照常跑與變更相稱的測試；commit gate（hygiene 測試與秘密掃描）照常。
2. 從最新的 `origin/main` 起：`git fetch origin main`，在 `origin/main` 上 commit，再 `git push origin HEAD:main`。用 `git diff --name-only origin/main HEAD` 確認沒有碰到「一定走 PR」的路徑。
3. 只做 fast-forward。被拒時 `git pull --rebase origin main` 後重 push；不得 force push。
4. 同一工作合成一個 commit 一次 push：`main` 每個 commit 都會跑一次 CI。`main` 的 CI 變紅時，下一個動作就是修好它。
5. guard 對 push 到 `main` 會要求確認（G7），這是預期的。
6. 走 PR 的變更由 Agent 自己合併，不等 Owner 審核（Owner 2026-11-11 決定，`workspace/decisions/2026-11-11-agent-merges-own-pr.md`）：PR 說明寫清楚目標、修改、測試結果與 `safety-reviewer` 結論（適用時），與變更相稱的測試在 session 內跑過後合併，並在對話用一行告訴 Owner 改了什麼。合併本身不是換版許可：換版與解 Recovery Gate 只在 `workspace/decisions/2026-11-12-paper-stage-agent-authority.md` 的該項已經生效、而且條件成立時由 Agent 自己做，其餘先問 Owner；`replay-entry`、停 Paper 與 `CLAUDE.md`「交易安全」各項照舊。
7. Session 被指定開發分支時，本規則就是 Owner 對可直接進 main 的變更 push `main` 的許可；要走 PR 的變更照舊推到指定分支並開 PR。
