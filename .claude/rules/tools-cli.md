---
paths:
  - "tools/**/bin/**"
  - "tools/**/lib/**"
  - "tools/*/CLI.md"
  - "tools/REGISTRY.yaml"
  - "internal/cloudtool/**"
---

# Tool 與 CLI 契約

## 使用邊界

- Agent 只能透過 `tools/REGISTRY.yaml` 登錄的 CLI 使用外部投資、資料、風控、券商與報告能力。
- CLI 缺少必要能力時，記錄 Tool Gap 並停止該步驟。不得改為直接呼叫第三方 API、SDK、資料庫或臨時腳本。
- CLI 只做資料、計算、驗證、風控、券商操作與報告輸出。CLI 不得自行發明或變更策略、方向規則、口數或資金政策；它可以確定性執行已批准且凍結的策略與安全規則，不要求 Agent 重複批准機械計算。

## CLI 設計要求

- 每個 CLI 都要定義輸入、輸出、Exit Code、錯誤與副作用，並寫在該 Tool 的 `CLI.md` 與 `tools/REGISTRY.yaml`。輸出必須可重現、可稽核，並能被其他 Agent 驗證。
- 會變更狀態的命令必須支援 `--dry-run` 或等價的預覽。
- Broker CLI 必須支援冪等、取消、查詢、對帳與 Kill Switch。
- 新增或改變外部 CLI Contract 是 Owner 決定，見 `rules/decision-change-control.md`。

## 通知

- 登錄 CLI 之外，唯一的通知例外是 Owner 批准且已驗證的 OAuth Connector。它只能傳送 Report CLI 已建立的去識別 Outbox；送達成功後，必須由 Report CLI 保存不可變的送達回執。
- 通知 Connector 不得接收正常作業內容、投資訊號、帳號、Email 地址、秘密，或未經 Report CLI 驗證的自由文字。
- Report CLI 的 SQLite、Outbox 與通知內容同樣不存秘密、原始帳號或原始收件地址，只存單向 SHA-256；狀態不明只能記為 `unknown`／`failed_closed`，任何失敗都不擴大權限。正式位置是 `.claude/rules/paper-runtime.md`「SQLite 與匯出」與「交易安全主線與非同步治理」。
- Connector 輸入在送出前被正式 Schema 拒絕時，必須再次確認同一 Alert 沒有 Receipt，之後只可更正一次。
- Connector 已接受、結果不明或更正後仍失敗時，不得盲目重寄；必須保留 Outbox，也不得宣稱已送達。
- 正式告警是 Go 控制面（`internal/papercontrol` 的 `Alert`／`Notify`）寫下的去識別紀錄：主機 `/var/lib/aiql-host/alerts/` 的 JSON 檔（Owner 以 `aiql-agent-paper acknowledge-alerts [最新看過的檔名]` 確認，`status` 列出未確認者；容器不在時同一交易日同一 component／status 只留一個檔，每次仍進 journal）、journald 的 `aiql-alert` err 行（`journalctl -t aiql-alert -p err`），以及容器在跑時 Runtime SQLite 的 `local_recorded` 回執；不得依賴本機 Credential Store、Agent 或 Connector。對外推播只有一條：Paper 主機的 LINE 通知（`workspace/decisions/2026-11-13-line-notification.md`）。它是 Go 控制面另一個每分鐘的檢查（`aiql-agent-paper line-notify`），事後讀這些告警檔，只送固定用語的去識別內容；它由主機自己執行，不是 Agent 的通知管道（Agent 的例外仍只有上面的 Connector），也不是告警紀錄的一部分，發不出去不改變上面任何一項。Email 與其他通道沒有，要不要加是另一個 Owner 決定。Connector 或 LINE 的送達都不能冒充正式的獨立告警證據。
- 活動 Investment Mandate 2.0.2 的 `notification_policy` 以 `normal_activity_interactive_session_report` 與 `connector_failure_fallback` 的 `interactive_development_session` 指互動式開發 session（現為 Claude Code）的對話回報，不是另一條投遞管道；正式後備仍是 Report CLI 的 outbox（`workspace/notifications/outbox`）。2.0.1 中同義的 `Codex` 字樣只留在歷史版本。2.0.2 的 `delivery_gate: host_control_plane_sns_publish_required` 是 AWS 時期的字樣，不改版；實際投遞以上一條的本機紀錄為準。

## Operational QA 證據

- Operational QA 只能透過 `ops`、`report` 或 Owner 在 Paper 主機執行的 `aiql-agent-paper` 動作取得或產生受限的測試證據。不得直接下 SQL，也不得呼叫第三方 API、Risk 或 Broker。
- QA 判定不得替代 Tool Gate，也不授予 Paper 擴張或 Live 權限。
