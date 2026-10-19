---
paths:
  - "deploy/**"
  - ".github/workflows/**"
  - ".dockerignore"
  - "scripts/release-scope.py"
  - "tests/cloud/test_trial_input_adapter.py"
---

# 部署與 CI

## 部署

- 正式部署由 Owner 輸入 `/deploy` 決定；dispatch 一律經過 settings 與 guard 的確認。合併 PR 不會部署，因為部署 workflow 都只能手動 dispatch。
- 只部署已整合並通過驗證的批次。失敗時先核對原始錯誤、實際部署版本（exact image digest）與復原狀態，建立可重現的目標驗證後才重試。不得只換 Release ID，也不得連續部署猜測性的修正。
- 如果問題只能在正式環境辨別，先寫下單一待驗假設、成功與失敗的訊號，以及安全的復原方式，再部署一次。
- 同類失敗重複出現或耗時超出預估時，停下來重估最短路徑，並回報主目標還差什麼；逾時不算完成。
- `live-runtime-promotion.yml` 只由 Owner 親自執行，guard 會擋下 Agent 的 dispatch。不得修改 workflow 或 environment 設定來削弱這道限制。
- 排程（timer）變更的程序見 `deploy` skill 的 `references/schedules.md`。改變排程時間或頻率是 Owner 決定。
- 部署過程需要暫停 Paper 時，依 `paper-ops` skill 記錄 `paper_was_active` 並在同一任務恢復 Paper；Go 編排器（`internal/papercontrol`）在成功、已知失敗、終態不明與 `KeepPaused` 時的實際行為見 `.claude/rules/paper-runtime.md`。

## Workflow 與 OIDC

- 依 Owner 決定，`cloud-operations` 與 `runtime-release` environment 只允許 main 部署。不得新增會從 `push`、`pull_request` 或非 main 分支取得這些 environment 或其 OIDC Role 的 workflow，也不得放寬 `deploy/aws/template.yaml` 的 OIDC trust 條件。
- 主 Stack 的 change set 只走 `infrastructure-change-set.yml`（`workspace/decisions/2026-10-19-infrastructure-change-set.md`），流程是 PR → `main` → dispatch `dry-run`、讀 summary → `execute`。
  - 它的 OIDC Role trust 在 AWS 端綁定 `main`、environment `infrastructure-change-set`、該 workflow 檔與 Owner 帳號（`deploy/aws/infrastructure-automation.yaml`）。
  - 不得放寬這些條件、擴大 OIDC Role 或執行身分的權限、移除 `deploy/aws/infrastructure-change-set.py` 的拒絕規則，或讓其他 workflow 取得這個 environment。
  - 影響 Paper 主機的變更（association、主機、磁碟），`execute` 前依 `paper-ops` 讓 Paper 暫停且空手。
- Runtime Release 維持明確 dispatch、GitHub OIDC 短期身分與 exact digest。Workflow 不得取得或傳遞交易秘密或專用 OpenAI key；這些秘密只在 Runtime 依 `rules/security.md` 注入。
- 部署、回滾或控制 Paper 的 workflow（`cloud-deploy`、`cloud-operations`、`cloud-runtime`、`paper-*` 等）與 OIDC／environment 設定的修改算 Paper 控制，回報完成前執行 `safety-reviewer`；其他 workflow 修改靠測試與 `repo-guard`。
- 腳本與 workflow 不得使用 `claude -p --bare`，因為它會跳過 hook 與 `CLAUDE.md`。

## 映像與開發治理分離

- `.dockerignore` 排除 `.claude`；Dockerfile 不得 COPY `CLAUDE.md` 或 `.claude`。Runtime 不得依賴開發治理文字。`tests/harness/test_image_separation.py` 會檢查這一點。
- Dockerfile 建置階段在 `COPY . .` 之後執行 `tests.cloud.test_trial_input_adapter`，所以這個測試只能讀取建置 context 內的檔案（Repository 扣掉 `.dockerignore`），不得讀取 `.claude/`。
- 其中 `AgentPaperInputAdapterTest` 由 `tools/ops/lib/trial_qa.py` 在 Runtime 映像內執行，只能讀取 Runtime 階段 COPY 進去的檔案。
- `scripts/release-scope.py` 把 `.claude/` 與 `CLAUDE.md` 歸為 `documentation_or_test`；不得改回或引入 `.agents/`。
