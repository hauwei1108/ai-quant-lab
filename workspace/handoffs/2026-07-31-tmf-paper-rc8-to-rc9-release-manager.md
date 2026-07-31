# RC8 → RC9 Release Manager 最小交接

## RC8 最終結論

- Release：`tmf-paper-rc-20260731-8`
- QA 結果：`unknown`
- 營運終態：`failed_closed`
- `can_enter_canary=false`
- `can_be_operational_ready=false`
- 不得啟用 RC8 Canary、Windows Watchdog、新風險排程、Paper 擴張或 Live。
- RC8 不得修補、回填或將部分通過項目拼裝成放行結果。

有效判定來源：

- Decision：`workspace/qa/decisions/operational-qa-decision-d14e6347a8dc075b1896.json`
  - SHA-256：`bd2cb9ccecaaf9b5fca9e2dc0e09b594bd134f2721bbcb551f96046be684b3bc`
- Result：`workspace/qa/results/tmf-paper-rc-20260731-8-canary-entry-unknown.yaml`
  - SHA-256：`6667bd853a6d5c27ac2ed177bbe2cd0ab9be64976991ff10681dacfd101fce67`
- Incident：`workspace/incidents/tmf-paper-rc8-independent-qa-runtime-unknown-20260731.yaml`
  - SHA-256：`aa64dd2389dc2da4c336c1c7ac9e8fe93ef6db45f19edeee1711768c24ca5d2e`
- Terminal handoff：`workspace/handoffs/2026-07-31-tmf-paper-rc8-qa-runtime-terminal.md`
  - SHA-256：`9a4da72a37a5bd82e7416bcd2548121ee8c8ca55c200fac0a29a43d165bfaa10`
- Quarantine 補充：`workspace/handoffs/2026-07-31-tmf-paper-rc8-quarantine-supplement.md`

## Quarantine

- 105 個 UTF-16 QA receipts 不是合格 Evidence，且可能含 capability Claim Token。
- 一份 Builder lifecycle Trace 含原始 Claim Token。
- 上述檔案只保留為本機失敗痕跡；不得提交、讀出、重述、改寫或刪除，也不得用於 RC9 驗收。

## RC9 必修項

1. **原生 UTF-8 Evidence**：由正式 CLI 原子寫入 UTF-8 JSON；禁止以 `Tee-Object` 或終端輸出重導製作驗收 Evidence。
2. **Token 僅限記憶體**：Claim Token 不得進入 Trace、Evidence、Outbox、Report、Handoff、日誌或 Git；所有輸出預設去敏並於提交前掃描。
3. **正式 Registry 與身分證據**：短期 QA Automation 必須有版本化 Registry entry，且控制面可驗證 actual model、reasoning、handler、project、cwd、sandbox 與執行身分。
4. **可驗證故障探針**：提供隔離且確定性的 SQLite readonly、Report unavailable、Audit unavailable 探針；必須證明安全終態、獨立告警與 fail-closed，不得只靠文字宣稱。
5. **Exclusive lease 安全衝突**：修正同內容 duplicate claim，使其冪等成功或安全短路；不得產生競爭 Claim、雙 Terminal、重複 Cycle 或超額 Retry。
6. **完整測試 receipts**：隔離 96-test 與 draft-retire 必須各有可驗證、晚於新 Frozen Plan 的原生 receipt。
7. **全量 Audit**：凍結及提交前掃描全部 Trace、Evidence、Outbox、Report、Handoff 與版本控制範圍；Audit、secret scan、事件鏈及 Evidence SHA-256 必須零阻塞。
8. **新 Release／新 Frozen Plan／獨立 QA**：RC9 重新建置並重新執行完整 canary-entry 驗收；不得沿用 RC8 的失敗或隔離 Evidence 充當通過證據。

## 不放寬的安全界線

- Operational QA 仍不得呼叫 Market、Strategy、Portfolio、Risk 或 Broker，不得取得交易或 Live 權限。
- 故障測試只可作用於隔離 Runtime；不得寫正式 Runtime、送 Paper／Live 委託或增加資本風險。
- 任一 required scenario 為 `failed` 或 `unknown`，整體仍須 `failed_closed`。
- RC9 通過 canary-entry 以前，既有 RC8 QA Automation維持 `PAUSED`，Canary 計數維持 0。
