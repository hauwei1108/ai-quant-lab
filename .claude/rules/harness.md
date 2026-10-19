---
paths:
  - "CLAUDE.md"
  - ".claude/**"
  - "tests/harness/**"
  - "scripts/harness-probes.ps1"
  - ".github/workflows/repo-guard.yml"
---

# 開發 Harness

本區的設計理由與 Owner 決定見 `workspace/decisions/2026-10-18-claude-code-harness.md`。

## 文字層

- `CLAUDE.md` 只放推論不出來、而且每次 session 都需要的事實。行數、字數與禁用字由 `tests/harness/test_context_budget.py` 強制，禁用字清單以該測試為準。
- 新的教訓改成 hook 規則、測試、skill reference 或 path rule，並註明是哪次失敗的對話或事件促成；不在 `CLAUDE.md` 加段落。
- 每條規則只有一個正式位置，其他地方只放指標。
- `.claude/rules/*.md` 必須有 `paths:` frontmatter；沒有 `paths:` 的 rule 每個 session 都會載入。
- Skill 與子 Agent 的 frontmatter 依 Claude Code 官方文件的欄位。由模型自動觸發的 skill，description 合計上限由測試強制。
- 不寫模型分級名稱，也不要求輸出模型建議；模型與 effort 寫在 settings、skill 或子 Agent 的 frontmatter。
- `plan-change` 與 `triage-alert` 用 `` !`command` `` 注入，沒有設定 `shell`，所以用預設的 bash；本機沒有 bash 時，這兩個 skill 會整個無法啟動。前提是保留 Git Bash（2026-10-18 確認在 `C:\Program Files\Git\usr\bin\bash.exe`）。要移除 Git Bash 時，先在這兩個 skill 加 `shell: powershell`，並把 `allowed-tools` 換成對應的 `PowerShell(...)` 規則。官方文件只保證 bash 規則會代換 `${CLAUDE_SKILL_DIR}`，所以 `triage-alert` 要改用不依賴這個變數的路徑。

## 確定性底線

- `.claude/hooks/guard.py` 是 PreToolUse 守門 hook：只用標準函式庫，不呼叫子程序或網路，設定 `onFailure: block`。降低風險的快速通道最先判定，永遠不回傳 deny 或 ask。
- `onFailure: block` 需要 Claude Code v2.1.295 以上；更舊的版本會忽略它，guard 崩潰或逾時時動作照常執行。最低版本就是 v2.1.295：用 `claude --version` 確認達到這個版本之前，不得宣稱 guard 出錯一律擋下（fail closed）。
- `.claude/hooks/commit_gate.py` 出錯時放行，而且非 git 指令必須立即結束，不得拖慢任何降低風險的動作。
- `.claude/hooks/**`、`.claude/settings*.json`、`.claude/launch.json`、`.claude/agents/**` 等 harness 檔案，以及四個安全規則檔 `rules/security.md`、`rules/decision-change-control.md`、`.claude/rules/trading-safety-code.md`、`.claude/rules/paper-runtime.md`，用編輯工具修改時需要 Owner 確認；用 shell 寫入、刪除、改名或 tree-copy 覆蓋會被 guard 擋下。對這些保護路徑的祖先目錄（例如 `.claude`、`.claude/rules`、`rules`）做遞迴刪除、移動、改名或解壓縮，也一併擋下；解壓縮、`rsync` 或遞迴複製到 Repository 根目錄、它的上層或家目錄，同樣擋下。萬用字元（`.cl*`、`r?les/*.md`、`**/*.md`）會拿去比對保護路徑。`cd`、`pushd`／`popd`、`cd -`、`git -C`、`env -C` 之後的相對路徑，以及巢狀 shell（`bash -c`、`eval`、`iex`、`cmd /c`）和 inline interpreter 程式碼裡的字面路徑與命令，都依追蹤到的目錄判定。不得加入 `disableAllHooks` 或任何繞過 hook 的設定。
- 腳本與 workflow 不得使用 `claude -p --bare`。
- 修改 guard、settings 或子 Agent 後，先跑 `python -B -m unittest discover -s tests/harness`，再跑 `scripts/harness-probes.ps1`：deny 與 allow probe 可以 headless 執行，ask probe 必須由 Owner 在互動式 session 確認。升級 Claude Code 或更換模型時也要重跑 probe 與 `/doctor`，並確認 `claude --version` 不低於 v2.1.295。
- probe 不得真的 dispatch workflow 或執行 broker 指令，只能用會先被擋下或唯讀無害的指令。

## 與 Runtime 分離

`.claude/` 不進 Runtime 映像（`.dockerignore`），`scripts/release-scope.py` 把它歸為 `documentation_or_test`。Runtime、決策 prompt 與在映像內執行的測試都不得讀取 `.claude/` 或 `CLAUDE.md`。
