# Go Trading Runtime Phase 1a Policy Lease Handoff

- task_id: `phase-1a-policy-lease`
- terminal_status: `complete`
- base_commit: `34721ee114a6605234c94be8e73ed74f3a35819d`
- plan: `workspace/plans/go-trading-runtime-phase-1a-1.0.0.yaml`
- plan_sha256: `a65f60f96ac17c00f81950b90354451c231dcc3f8c4c8ff72fa69307ebe3ea4f`
- scope: `workspace/governance/operating-scope/ai-quant-lab-go-agent-runtime-1.1.0.yaml`
- scope_sha256: `53e0bbf1c6ef8d275d725e6d52a61df5efb076e8a8ae81b91c9c4757bf0061cd`
- model_route: `gpt-5.6-luna / medium`

## Changed paths

- `internal/policylease/policylease.go`
- `tests/policylease/policylease_test.go`
- `workspace/handoffs/go-trading-runtime-phase-1a-policy-lease.md`

## Implementation

完成標準函式庫 JSON Policy Lease Module：

- `DecodeStrict([]byte) (Lease, error)` 使用標準函式庫、拒絕未知欄位、尾端 JSON 與缺少必要欄位。
- `Validate(Lease, time.Time) error` 驗證 schema、Lease 識別資訊、時間有效期、三種 required Session、invalidation conditions、策略配置、權重與本期 `max_contracts` 範圍。
- 支援交易 Lease 與明確 no-trade Lease；驗證失敗採固定且不回顯輸入的錯誤。
- 已補強 fail-closed：每個 `WeightBPS` 必須為 `1..10000`，累計權重在加總前檢查上限以避免整數 overflow；no-trade 帶策略或非零 `max_contracts`、以及負數 `max_contracts` 均拒絕。
- 未加入 dependency、未讀取既有策略 YAML、未接觸 Risk、Broker、Paper、Live、Automation 或既有 foundation。

## Tests

- `& 'C:\\Program Files\\Go\\bin\\go.exe' test ./internal/policylease ./tests/policylease`：通過。
- 新增並通過極端權重（`10001` 與 `int` 最大值）拒絕、no-trade 帶策略拒絕、no-trade 非零風險上限拒絕、負數 `max_contracts` 拒絕測試。
- `git diff --check`：通過。

## Blockers

- 無本 task blocker。
- 未執行 commit 或 push，依 Frozen execution envelope 留給父 Thread 整合。

## Handoff

- handoff_path: `workspace/handoffs/go-trading-runtime-phase-1a-policy-lease.md`
- handoff_sha256: `SELF_HASH_EXCLUDED`
- next_step: `父 Thread 驗證本 Handoff 與 write set 後，將 Policy Lease 與 Runtime Cycle 子任務 fan-in，再交由 Terra 執行 Runtime integration。`
