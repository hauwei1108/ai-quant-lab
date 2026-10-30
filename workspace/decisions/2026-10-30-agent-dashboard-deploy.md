---
decision_schema_version: 1
decision_id: agent-dashboard-deploy-20261030
date: 2026-10-30
owner: Repository Owner
status: approved_for_dashboard_releases
decision_source: On 2026-10-30 the Owner asked in the project thread why hauwei-admin cannot run the Dashboard build commands for them (about 18:00 Taipei) and picked "要，照研究機方案做" on the decision card that proposed building the Dashboard image on the research host and having the agent install it on the Paper host.
amends: build-on-research-host-20261030
authority_effect: no_change_to_paper_or_live_authority
investment_decision: false
risk_approval: false
execution_authorization: false
live_effect: none
---

# Dashboard 映像由研究機建置、Agent 安裝

## Owner 決定（2026-10-30）

1. 研究機 Document `ai-quant-lab-research` 加 `build-dashboard <commit>[:<請求>]`：只建 `origin/main` 上的 commit，以 Dockerfile 的 `dashboard` target 建 `linux/arm64` 映像，只保留 label `org.aiql.component=dashboard` 的結果，經 `transfers/paper/builds/<commit12>/dashboard-image.tar.gz` 的預簽網址上傳。
2. Paper 主機 Document `ai-quant-lab-agent-paper-ops` 加 `import-dashboard <commit>:<請求>`，由 `aiql-agent-deploy` 執行：commit 在 `origin/main` 上且不比上一次安裝的 Dashboard 舊；sha256、OCI layout、tag、image ID、各層與平台的核對同 `import-release`；通過後才以本機 image ID 執行 `aiql-agent-paper release-dashboard`。這是 `aiql-agent-deploy` 唯一會執行的 `aiql-agent-paper` 動作。
3. `release-dashboard` 本身不加進指令單：Agent 只能安裝自己剛核對過的研究機建置。
4. Dashboard 只讀，`release-dashboard` 核對 Paper 受保護狀態不變並在失敗時恢復原本的 Dashboard，所以 `import-dashboard` 不需要 Paper 空手，也不需要逐次核准。`install-control`、`upgrade-paired` 等的規則不變。

## 已知風險

- 與 `2026-10-30-build-on-research-host.md` 相同：研究機被入侵就能換掉 Dashboard 映像。Dashboard 映像內的 runner 與 systemd unit 會由 `release-dashboard` 以 root 安裝到主機，所以這個信任範圍包含 Paper 主機的 root；sha256 只保證傳輸完整。
- Dashboard 是 Owner 看 Paper 狀態的介面；壞掉的 Dashboard 不影響交易，但會讓 Owner 看不到資料，直到下一次安裝或還原。

## 狀態

- 2026-10-30：已核准；實作 PR（本次）。生效需要 Owner 合併、更新 stack `ai-quant-lab-paper-host` 與 `ai-quant-lab-research`，研究機 `prepare` 一次取得新的 entry，Paper 主機安裝一次含新 `aiql-agent-deploy` 的控制包（`install-control`，照舊需要 Owner 核准且 Paper 空手）。第一次實機建置與安裝 `not_observed`。
