# Go Paper 編排器接手與切換

本決定承接 `workspace/decisions/2026-10-17-go-paper-orchestration.md`（Codex 時代核准，Owner 以「全部集中到新的 Go 編排器」「舊的就不必保留了」選擇方向），由 Owner 於 2026-10-19 在 Claude Code session 中逐項確認接手方案的四個決定。範圍不變：不改策略、商品、Session、持倉／損失硬上限、Risk、Broker 唯一出口或 Live 權限。

## Owner 決定

1. **切換由 Owner 在 Console 執行（一次性例外）。** `workspace/decisions/2026-10-18-aws-access-and-infrastructure-automation.md` 規定，全自動 OIDC 基礎設施 workflow 落地前，開發用憑證邊界以外的變更一律 fail closed。Go Host 接管必須更新主 Stack 的 HostControlAssociation，等同主機最高權限，開發用憑證依底線無法執行。Owner 選擇為這次接管開一次性例外：Agent 準備請求、change set 與操作手冊，Owner 在 AWS Console 執行 apply 與 cleanup change set；只有需要復原時才另外執行 recover change set。此例外只適用這次接管，不新增任何長期權限；全自動 workflow 仍是後續工作。
2. **以固定檢查清單取代 QA 計畫工具（一次性例外）。** `report operational-qa-plan` 的 schema 1／2 綁定已退役的 Codex 桌面 Automation 與 Windows Service，沒有 AWS 格式，因此現行規則會讓這次完整 Operational Release fail closed。Owner 選擇一次性例外：Agent 在任何測試情境開始前 commit 一份檢查清單，綁定確切的 Runtime image digest 與 Host bundle SHA，分開列出啟用前項目與之後的 operational_ready 項目，由 Owner 判定通過與否。交易安全仍由程式強制，不依賴此工具。
3. **切換時間。** Owner 表示「不用管時間，反正現在只是 paper 不影響線上」：準備完成後，在程式允許的第一個時段切換。程式強制的限制不變：08:15 到 13:59 不切換，切換時必須空手、沒有活動或未知委託、沒有 Gate 與 pending 操作。因 Owner 要在 Console 執行，Agent 在 Owner 方便時才產生 30 分鐘有效的請求。
4. **單向切換。** 切換成功前的任何失敗都會自動退回舊版。切換成功後，Go 會清除自己的復原紀錄，不提供退回舊 Bash Host 的路徑。若 Owner 的檢查清單判定不通過，Paper 保持暫停且空手，修正 Go 後再恢復。舊 bundle 與 image 保留在 AWS，但不是自動退回路徑。

## 驗證與完成

- 完整 Operational Release 依 `.claude/skills/paper-ops` 執行：寫程式的 session 以外需要獨立審查（Owner 啟動的 `/code-review ultra`），`safety-reviewer` 只做有界的安全檢查。
- 完成回報分開寫 `code_fixed`、`control_plane_verified`、`runtime_started`、`full_cycle_completed`。沒有觀察到的委託、成交、持倉、停損、歸零或對帳層寫 `not_observed`，不為了驗收製造交易。
