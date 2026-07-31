# RC8 QA Evidence Quarantine 補充交接

- `release_id`: `tmf-paper-rc-20260731-8`
- `created_at`: `2026-07-31T14:05:08+08:00`
- `terminal_result`: `unknown / failed_closed`
- `canary_permitted`: `false`

RC8 封存前的提交掃描確認 `exact-ops-cli-lifecycle` Builder Trace 含原始 Claim
Token。該檔已從 Git 提交範圍排除；本地失敗痕跡不得刪除、改寫或揭露。

RC8 Release Manifest 保留該 Trace 的歷史 path／SHA-256 引用，但遠端版本刻意不物化
該敏感檔。因此 RC8 不可作為可重建、可放行 Release；這與既有
`unknown / failed_closed` Decision 一致，不得修補或回填 RC8。

RC9 必須以原生 `ops qa runtime-smoke` 取代會輸出 Claim Token 的 Builder
生命週期捕捉方式，並在提交前掃描所有 Trace、Evidence、Outbox、Report 與 Handoff。

本補充不改變資金、Risk、Broker、Paper 或 Live 權限；新風險排程、RC8 Canary 與
Windows Watchdog 繼續維持暫停。
