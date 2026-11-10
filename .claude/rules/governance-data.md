---
paths:
  - "rules/**"
  - "workspace/decisions/**"
  - "workspace/context/**"
  - "workspace/releases/**"
  - "workspace/automation/**"
  - "workspace/governance/**"
  - "strategies/**"
---

# 政策、Context 與 Release 資料

- `rules/` 是 Runtime 讀取的政策資料，整個目錄會複製進映像；這些路徑的變更多數會被 `scripts/release-scope.py` 歸為 `binding_review`。目錄索引見 `rules/README.md`。
- 綁定 SHA 的檔案不得原地修改：`rules/experimental-paper-entry.md`、`rules/tmf-multi-day-paper-1.8.0.yaml`、Release 綁定的 Risk／Broker 政策，以及 `workspace/automation/prompts/` 中被 Release 綁定的 prompt。要改就建立新版本檔，隨新的 Paper Release 生效。`rules/experimental-paper-fast-path.md` 與 `rules/paper-roster.yaml` 也綁定 SHA，但設計上就是隨每次 Paper Release 原地修改（名單一行一策略）；改了就必須走新 Release，不得只改檔不換版。新增綁定 SHA 的檔案時，仿照既有 prompt 在 `.gitattributes` 加 `-text -diff`。
- 重大變更（市場／商品範圍、資金與 Risk 上限、Paper／Live 權限、Broker、外部契約、正式部署、排程、重大架構、不可逆遷移）需要 Owner 決定與版本化 Decision，程序見 `rules/decision-change-control.md`。例行 domain 結論記在各自的 Artifact，不建立 Decision。
- `workspace/decisions/` 是歷史紀錄：不得改寫既有 Decision；改變決定時另建新版，並寫明它取代哪一份。
- Task Context 必須精確且可驗證。Research、Shadow、Paper 與 Live Context 不得混用，也不得從歷史 Context 或聊天內容推定權限。不得寫入 `live_trading_approved: true`。
- 策略規則、Regime 規格或適用狀態改變時，必須建立新的 Strategy Version，不得改寫已登錄的版本。生命週期與 Agent 可自主調整 Experimental Paper 策略的範圍，見 `rules/strategy-lifecycle.md`。
- Risk 與 Broker 政策檔不得靠推測刪除，處理方式見 `.claude/rules/trading-safety-code.md`。
- 已退役 Release 的 Manifest 與 Evidence 從目前工作樹移除，歷史只留在 Git；不建立 `archive/` 或相容副本。
