---
paths:
  - "internal/paper*/**"
  - "internal/agentpaper*/**"
  - "internal/multidaypaper/**"
  - "internal/runtime*/**"
  - "internal/opsruntime/**"
  - "internal/operationlog/**"
  - "internal/alertstore/**"
  - "internal/scheduler/**"
  - "cmd/**"
  - "deploy/host/**"
  - "tools/ops/**"
  - "scripts/check-paper.py"
---

# Paper Runtime

## 交易安全主線與非同步治理

- 交易安全主線只包含當下完成委託、部位、保護停損、取消、強制歸零、Snapshot、Reconcile 及其不可變 Terminal 所需的工作。
- Memory、Research、Repository Audit、AI Cost、Email 與通知、Review、Live Readiness、Git 都是非同步治理：不得延遲、阻止或改寫已完成的交易安全 Terminal，也不得回寫不可變的交易終態。
- 交易或當次必要證據失敗，可以阻止下一次新增風險或 Release 推進，但不得阻止取消、停損、Risk Exit 或歸零。
- AI Cost 超標只通知。全 Repository 的維護狀態不阻止工作。
- Runtime、Control Plane、Dependency 或 Evidence 狀態不明時，只能記為 `unknown` 或 `failed_closed`，不得推定成功。
- 任何失敗都不得擴大資金、Risk、Broker、Paper 或 Live 權限。

## Cycle 狀態語意

狀態定義在 `tools/ops/migrations/001_initial.sql`：Cycle 為 `planned → running → transaction_safe → governance_pending → completed`，任何不可驗證的狀態轉 `failed_closed`；Schedule 為 `due → claimed → running → terminal`，Lease 逾期且沒有 Terminal 時轉 `expired`。

- `transaction_safe` 只表示交易安全終態已封存，此時 `governance_pending` 仍可存在。
- 全部 required Schedule 與治理 Gate 完成，Cycle 才可 `completed`。`completed` 不得冒充策略驗證、Runtime Canary 或 Live Readiness，`completed` 這個字本身也不代表成功。
- 狀態只能前進。相同冪等鍵加相同內容可以重播；內容不同的衝突必須拒絕。
- 每個 `release_id + cycle_id + schedule_id + attempt` 只有一個 Claim 勝者。競爭的 Trigger 一律拒絕為 `schedule_claim_conflict`，不得取得原 Claim Token、開第二條流程或增加 Risk／Broker 權限。
- 有兩種 Watchdog，權限都不含啟動投資 Agent、Risk、Broker 或交易流程：
  - ops 週期 Watchdog（`ops schedule watchdog`）只標記缺漏與逾期並建立 Alert，不重跑流程。重試只依 Contract 的 `retry_policy` 由 Runtime 執行。
  - Host 容器 Watchdog 只檢查 Paper Container、Host Broker 與 Unix Socket，不健康時以同一 exact digest 重建 Paper 容器並告警；Recovery Gate 存在時不重啟 Paper。

## SQLite 與匯出

- Go Runtime 的 Paper、Risk、Broker、Reconciliation、Review、Runtime mutation 與 Alert 在同一個 SQLite Transaction 提交。SQLite 是營運紀錄的主資料源，永久 append-only；錯誤只能新增更正紀錄，不得就地修改或刪除（migration 的 `RAISE(ABORT ...)` trigger 強制）。
- SQLite、Log、Report、Outbox 與通知不得保存秘密、Claim／Session Token、原始帳號、原始收件地址或券商憑證；需要關聯時只保存單向 SHA-256。這些 capability material 只能短暫存在程序記憶體。
- 不得為每個事件在 Repository 建立鏡像檔。只有明確的備份、QA 或 Qualification 批次可以產生可重現匯出，並記錄範圍、來源資料庫版本與 SHA-256；目的完成後由產生它的工作移除。
- 資料庫檔、WAL 與 SHM 不得提交；Migration、Schema 與 CLI 必須提交。

## 計畫性暫停與恢復

暫停與恢復已由程式強制（`deploy/host/paper_switch.py`、`deploy/host/daily_release.py`）。程式的實際行為如下，修改這段程式時不得移除：

- 暫停前記錄 `paper_was_active` 與完整 timer set（snapshot）。
- 失敗或回滾時恢復暫停前的原 snapshot。Recovery Gate 存在或 Live 隔離不明時不自動恢復，改為保留 Recovery Gate。
- 成功時啟用目標 Release 的完整 timer set（Portfolio 由 `daily_release.py` 的 `matches()` 核對，Trial 由 `paper_switch.py` 核對），不看暫停前的 `paper_was_active`。
- 只有帶 `keep_paused` 才在成功後保持暫停；只有 Portfolio 的 `daily_release.py` 支援，Trial 的 `paper_switch.py` 沒有這個選項。它只由 `paper-daily-migrate` 的 `object_key=<release-id>/paused-validation-YYYY-MM-DD` 觸發，屬於 paused repair，要求暫停前所有 Paper timers 已是 disabled／inactive（`require_paused_repair`），而且只在 Owner 明確要求保持暫停時使用。
- Paper 原本在跑、Owner 要求部署後保持暫停時，不能直接用 `keep_paused`：先以 `cloud-operations.yml` 的 `agent-paper-safe-close`（取消、歸零、對帳後停用交易 timers）安全暫停並確認終態，再走上述 paused-validation（safe-close 移除活動 Context 後的候選準備見 `docs/operations/aws-cloud-runtime.md`）。
- Broker、Risk、委託、部位、歸零或對帳的安全終態不明時保持暫停，先做 Snapshot、Reconcile 與 Recovery Gate。

操作程序與回報方式見 `paper-ops` skill。驗收的觀察值是：目標 Release 的完整 timer set 都是 enabled／active（帶 `keep_paused` 時都是 disabled／inactive）、exact image 一致、Live stopped。

## 完成回報

先寫出實際受影響鏈與預期終態。回報時分開寫 `code_fixed`、`control_plane_verified`、`runtime_started`、`full_cycle_completed`，四欄的值依 `paper-ops` 的 end-to-end-chain reference「完成回報欄位」；未實際走過的委託、成交、持倉、停損、歸零、對帳層另外逐層標 `not_observed`。

## 邊界

- Runtime 的秘密注入與 OpenAI key 邊界以 `rules/security.md` 為準。
- AWS 決策容器（`internal/paperday`、`deploy/host/aiql-agent-paper`）裡的 Codex 是 Runtime 元件，不要改名。它的 prompt 由 Release 綁定 SHA，要改就建立新版本檔，隨新的 Paper Release 生效。
- 改到 Paper 控制、排程、恢復或部署路徑時，回報完成前執行 `safety-reviewer`。
