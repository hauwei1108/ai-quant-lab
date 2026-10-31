---
decision_schema_version: 1
decision_id: agent-host-max-allowlist-20261030
date: 2026-10-30
owner: Repository Owner
status: approved_for_agent_host_commands
decision_source: On 2026-10-30 the Owner asked in the project thread "這些指令 hauwei-admin沒辦法做嗎?" (17:57 Taipei) about the host commands still pasted by hand, then answered "擴大到極限" (17:58 Taipei).
extends: agent-host-deploy-20261029
authority_effect: no_change_to_paper_or_live_authority
investment_decision: false
risk_approval: false
execution_authorization: false
live_effect: none
---

# Agent 白名單擴大到 Owner 專屬清單以外的所有主機動作

## Owner 決定（2026-10-30）

1. 指令單 `ai-quant-lab-agent-paper-ops` 再加入 `docs/operations/paper-host.md`「主機動作」中其餘的 Owner 動作，全部以 root 執行 `/usr/local/bin/aiql-agent-paper`：
   - 觀察：`logs <paper|live|development>:<行數>`（指令單把冒號拆成兩個參數）。
   - 降低風險與恢復：`stop <paper|live|development>`、`recovery-order <client_order_id>`、`recover-stale-context`。
   - 交易日：`select-strategy <請求>`（只能讓某交易日 cash）、`prepare-input premarket`、`rehearse <object_key>`、`portfolio-rehearse <請求>`、`replay-entry <object_key>`。
   - 換版與單元：`release-development <image>`（只動 Development，映像要先經 `import-release` 載入）、`install`。
   每個動作保留原本的 Go 檢查，指令單不放寬任何一項。例外要注意：`prepare-input premarket` 不取鎖、不要求暫停；`stop paper` 檢查暫停、閒置、Gate 與 tick 鎖，但不核對零部位。
2. `2026-10-28-agent-host-commands.md` 第 7 項的「永不進白名單」清單只拿掉 `complete-recovery`，其餘不變：`stage-live`、`refresh-secrets`、`install-host-broker`、`bootstrap*`、`portfolio-recover`、`recover-release`、`validate-shioaji`、`start`、`switch-paper`，以及任何讀 `/etc/aiql/secrets` 或 `/run/aiql-secrets` 的方式。`run-host-tool` 會在主機上以交易秘密登入 Shioaji，屬於這一類，仍由 Owner 執行。`complete-recovery` 自 2026-10-31 起改由 Agent 依 `2026-10-28-agent-host-commands.md` 第 6 項的條件執行（Owner 2026-10-31 決定）。
3. `replay-entry` 會以獨立 Replay Cycle 重新送出一筆模擬進場，`stop paper` 之後 Agent 無法再 `start`，兩者和換版一樣，只在 Owner 於對話中點名該次動作後執行；`stop paper` 前另以 `status` 確認零部位。`prepare-input premarket` 只在當日 08:15 擷取失敗、且不與 `decide-signal` 同時時重做，否則同一路徑的暫存檔互相刪除，當日決策 fail closed（少一天交易，不增加風險）。這些核准只由對話約束，指令單與 `guard.py` 不檢查。另外，`deactivate`、`safe-close`、`stop live`、`recovery-order` 是降低風險的動作，不等待核准，事後在對話回報原因與結果。
4. `logs` 的輸出會留在 Run Command 紀錄。Agent 讀到任何像秘密或原始帳號的內容，依 `rules/security.md` 視為外洩並請 Owner 撤銷重發；Development container 有 FinMind token（issue #167）。
5. Dashboard 映像的匯入與 `release-dashboard` 由另一變更經 `aiql-agent-deploy import-dashboard` 處理（先核對映像），不直接放進白名單。
6. IAM 邊界不變：`F1HostCommands` 已放行這份 Document＋Paper 主機，加動作只改 Document。CloudFormation stack 更新、刪除 EBS 快照等 AWS 層的寫入仍由 Owner 執行；讓 Agent 能更新 stack 就等於能自己改白名單，不在本決定範圍。
7. 研究機 Document `ai-quant-lab-research` 已涵蓋入口程式的全部動作，不需改。crypto 實盤機的 `CQL-Research` 由 crypto-quant-lab 維護，不在本 Repo。

## 狀態

已核准；實作 PR（本變更）。尚待：合併、Owner 更新 stack `ai-quant-lab-paper-host`（只換 Document，不替換主機）。
