---
paths:
  - "tools/broker/**"
  - "tools/risk/**"
  - "tools/portfolio/**"
  - "internal/paperrisk/**"
  - "internal/paperbroker/**"
  - "internal/agentpaperexecution/**"
  - "internal/papercontract/**"
  - "internal/toolclient/**"
  - "internal/hosttool/**"
  - "deploy/host-broker/**"
  - "rules/*risk-policy*"
  - "rules/paper-broker-policy*"
---

# 交易安全程式碼

這些路徑承擔 `CLAUDE.md` 交易安全條款的實際執行。修改不得削弱下列行為；做不到就停下來問 Owner。

## 不可削弱的程式行為

- Risk 結果固定 `overridable=false`。Broker 只接受 `source_tool=risk`、`authorized=true`、`overridable=false`、Task 與 Mode 精確相符且未過期的 Authorization，其他一律拒絕。
- Shioaji SDK 只在 `tools/broker/lib/session.py`（Broker）與 `tools/market/lib/sources.py`（唯讀行情）載入；其他模組不得 `import shioaji`。
- 下單 API（`place_order`）只在 `tools/broker/bin/broker.py` 經 `simulation_session`（`simulation=True`）的路徑呼叫，Go 端與 Host 端只能經 `internal/hosttool` 與 `deploy/host-broker/gateway.py` 的指令／Context／client order id 白名單進入。
- 委託狀態不明時只走 Status 與 Reconcile：同一 client order id 冪等重播並回報 `order_resent=false`，不得產生新的 client order id 重送。
- 送單 Authorization 只接受 paper／simulation。`production_session`（`simulation=False`）只供 `mode: production_read_only` Context 的帳務查詢、快照與候選驗證，不得接上下單、取消或改單 API。不得新增 Live 下單路徑、正式環境切換參數或繞過 Kill Switch 的路徑。
- 只做取消、停損、降低部位、歸零、Snapshot、Reconcile 或 Kill Switch 的路徑，不得加上等待規劃、審查、通知、AI Cost 或 Git 的相依。
- 緊急停止：Paper 的實際停止路徑是 Owner 在主機執行的 `sudo aiql-agent-paper deactivate`（停用交易 timers）與 `sudo aiql-agent-paper safe-close`（取消、歸零、對帳後停用），由 Go 控制面執行並留下 Recovery Gate；主機上的 watchdog 與 failure-safety 服務不經任何人自行降低風險；`broker kill-switch` 只寫本地狀態檔，Runtime、gateway 與控制面都不讀它。不得把這兩條路徑接上任何等待，也不得宣稱 `kill-switch.json` 會停止 Paper。
- 測試只能使用 simulation、fake 或 fixture，不得送出 Live 委託。
- 狀態不明只能記為 `unknown`／`failed_closed`、任何失敗都不擴大權限，以及 SQLite、Outbox 與通知不存秘密、原始帳號或原始收件地址（只存 SHA-256），以 `.claude/rules/paper-runtime.md`「交易安全主線與非同步治理」與「SQLite 與匯出」為準；這些路徑同樣適用。

## 刪除與政策檔

- Risk、Broker、Secret、Kill Switch、Live、fail-closed 與資料庫 migration 項目（政策檔、預設值、fallback、fixture、測試）不得靠推測刪除。必須先確認其安全效果由唯一且不可繞過的現行機制承接；無法確認就保留並開 issue。本條是這類刪除的唯一正式位置，其他地方只放指標。
- `rules/*risk-policy*`、`rules/paper-broker-policy*` 已被 Release 綁定 SHA 的版本不得原地修改。要改就建立新版本檔，隨新的 Paper Release 生效。
- 提高硬上限、改變 Broker 能力或擴大 Paper／Live 權限是 Owner 決定，見 `rules/decision-change-control.md`。

## 驗證與分流

- 修改後跑受影響的 `tools/risk/tests`、`tools/broker/tests`、`tools/portfolio/tests` 與 Go package 測試；回報完成前執行 `safety-reviewer` 子 Agent，並附上它的結論。
- 先看是否符合 `rules/experimental-paper-fast-path.md`「既有範圍內的有界修復」的全部條件；無法證明仍在原契約內時，不得走修復路徑。
- 不是有界修復時，是否需要完整 Operational Release 以 `paper-ops` 的 operational-release reference「何時適用」為準（本檔不另列觸發條件）。
- 每一種情況由誰做獨立檢查，以 `paper-ops` skill 為準。
