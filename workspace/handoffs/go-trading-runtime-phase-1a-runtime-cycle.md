# Go Trading Runtime Phase 1a：Runtime Cycle 子任務交接

- task_id: `phase-1a-runtime-cycle`
- terminal_status: `complete`
- base_commit: `34721ee114a6605234c94be8e73ed74f3a35819d`
- plan: `workspace/plans/go-trading-runtime-phase-1a-1.0.0.yaml`
- plan_sha256: `a65f60f96ac17c00f81950b90354451c231dcc3f8c4c8ff72fa69307ebe3ea4f`
- scope: `workspace/governance/operating-scope/ai-quant-lab-go-agent-runtime-1.1.0.yaml`
- scope_sha256: `53e0bbf1c6ef8d275d725e6d52a61df5efb076e8a8ae81b91c9c4757bf0061cd`
- changed_paths:
  - `internal/runtimecycle/cycle.go`
  - `tests/runtimecycle/runtimecycle_test.go`
  - `workspace/handoffs/go-trading-runtime-phase-1a-runtime-cycle.md`
- tests:
  - `C:\Program Files\Go\bin\go.exe test ./tests/runtimecycle ./internal/runtimecycle` — passed; includes fail-closed whitespace validation, signal-conflict/cash and zero-target cash no-trade, mandatory zero-exposure reconciliation, and direct-completion rejection from `no_trade`/`risk_rejected`
  - `git diff --check` — passed
- blockers: none
- handoff_path: `workspace/handoffs/go-trading-runtime-phase-1a-runtime-cycle.md`
- handoff_sha256: `SELF_HASH_EXCLUDED`
- next_step: `父 Thread 完成 fan-in 驗證後，交由 Terra 整合 internal/runtime 與離線 Runtime CLI。`

## 已完成

建立無外部副作用的 `internal/runtimecycle` public state-machine seam：

- 僅接受 `day`、`night`、`cross_midnight`。
- 僅允許明確的 forward-only lifecycle transitions。
- 強制 lease → signal → target → risk → execution → reconcile → completed 順序。
- risk rejection 與 explicit no-trade 均不可進入 execution。
- 所有接受事件具 deterministic sequence 與非空 `reason_code`。
- `completed`／`failed` 為 terminal；相同最終 terminal event 可 idempotent replay，衝突或後續非終端事件拒絕。
- `Snapshot` 回傳 defensive copy。

本子任務未加入 dependency、未修改 shared foundation、未接觸檔案／網路／資料庫／Broker／Risk／Paper／Live／Automation，且未 commit 或 push。

## Fan-in review correction

`StateNoTrade` 與 `StateRiskRejected` 現在必須經過 `EventReconciled` → `StateReconciled`，再由 `EventCompleted` 結束。所有 cash／no-trade 與 risk-rejected 測試均驗證 history 含 reconciliation 且不含 `execution_submitted`；直接 completed 會 fail closed。
