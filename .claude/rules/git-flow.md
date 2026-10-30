---
paths:
  - "docs/**"
  - "workspace/**"
  - "README.md"
  - "CONTEXT.md"
---

# 直接進 main 或走 PR

預設走 PR。只有整批變更的每個檔都在「可直接進 main」清單內，才可以不開 PR、直接 push 到 `main`。目的是少開只改紀錄的小 PR，不是放寬交易程式的檢查。Owner 於 2026-10-30 定下這條界線。

## 可直接進 main

- `docs/**`，但 `docs/operations/**` 除外。
- `workspace/plans/**`、`workspace/logs/**`、`workspace/tool-gaps/**`、`workspace/README.md`。
- 根目錄 `README.md`、`CONTEXT.md`。
- `workspace/decisions/**` 的新增 Decision 或狀態更新（例如標成生效），三個條件都要成立：
  - 只記錄 Owner 已在對話中明確做的決定；
  - 不授予或擴大 Paper／Live 權限，不提高資金或 Risk 上限，不改 Broker、部署或排程；
  - 沒有被其他檔以資料引用（判定同 `repo-guard` 的 `go-check`：`git grep` 找得到這個路徑就算被引用）。

## 一定走 PR

- 清單以外的所有路徑，包括程式、測試、`tools/`、`rules/`、`strategies/`、`workspace/research/`、`workspace/context/`、`workspace/releases/`、`workspace/automation/`、`workspace/governance/`、`deploy/`、`.github/`、Dockerfile。
- `CLAUDE.md` 與 `.claude/**`：安全規則、guard hook 與 skill 本身的修改要留下可審的 PR。
- `docs/operations/**`：Owner 會照抄到主機的指令。
- 混合變更：只要有一個檔不在清單內，整批走 PR，不把同一件事拆成兩半。

## 做法

1. 從最新的 `origin/main` 起：`git fetch origin main`，在 `origin/main` 上建本地分支並 commit，再 `git push origin HEAD:main`。
2. 只做 fast-forward。被拒時 `git pull --rebase origin main` 後重 push；不得 force push。
3. commit gate 照常跑（hygiene 測試與秘密掃描）；push 前用 `git diff --name-only origin/main HEAD` 確認每個檔都在清單內。
4. 同一工作的多筆紀錄合成一個 commit 一次 push：`main` 每個 commit 都會跑一次 CI（`go-check` 對這些路徑會跳過 Go 測試，`repo-guard` 仍會跑）。
5. guard 對 push 到 `main` 會要求確認（G7），這是預期的。
6. Session 被指定開發分支時，本規則就是 Owner 對清單內變更直接 push `main` 的許可；清單外的變更照舊推到指定分支並開 PR。
