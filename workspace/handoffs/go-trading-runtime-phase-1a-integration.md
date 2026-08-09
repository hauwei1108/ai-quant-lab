# Go Trading Runtime Phase 1a 整合交接

- task_id: `phase-1a-runtime-integration`
- terminal_status: `complete`
- base_commit: `298828fa5760a11d23939f453216636217fb02f6`
- plan: `workspace/plans/go-trading-runtime-phase-1a-1.0.0.yaml`
- plan_sha256: `a65f60f96ac17c00f81950b90354451c231dcc3f8c4c8ff72fa69307ebe3ea4f`
- scope: `workspace/governance/operating-scope/ai-quant-lab-go-agent-runtime-1.1.0.yaml`
- scope_sha256: `53e0bbf1c6ef8d275d725e6d52a61df5efb076e8a8ae81b91c9c4757bf0061cd`
- policy_lease_handoff_sha256: `edfcb5b35ed9ed1c801f9dabe54d6da776d13c4f14e6fb0fa6df65a4c281a867`
- runtime_cycle_handoff_sha256: `76a135971ece2cb458f2ec04d31d8046fb6254328785601e9c0e58ac1e3f09b5`
- model_route: `gpt-5.6-terra / high`
- operational_effect: `none`

## Changed paths

- `internal/runtime/runtime.go`
- `internal/runtime/replay.go`
- `internal/runtime/evidence.go`
- `cmd/quant-runtime/main.go`
- `tests/runtime/runtime_test.go`
- `tests/runtime/cli_test.go`
- `workspace/handoffs/go-trading-runtime-phase-1a-integration.md`

## 完成內容

- 建立唯一 public `Run(ctx, RunInput) (RunResult, error)` 深模組；Runtime 擁有 Lease 驗證、訊號完整性、加權彙總、目標限制、事件排序、執行閘門、position reconciliation、證據提交順序與 fail-closed 行為。
- market、signal、portfolio、risk、execution 與 position reconciliation ports 均嵌入 runtime package 的 unexported marker；package 外無法實作交易能力 adapter。Phase 1a 僅由 deterministic ReplayAdapter 提供 sealed ports，測試失敗透過 ReplayConfig 注入。
- execution submit 與 position reconciliation 已拆分：no-trade、cash 與 risk-rejected 均以 expected position `0` reconciliation 後才能 completed；核准路徑才 submit，再以 target reconciliation。
- 實作 offline-only `quant-runtime run --input <strict-json-file> --output <artifact-path>`。只接受嚴格 JSON，輸出僅可位於 `os.TempDir()` 之下；stdout 僅寫入一個既有 contract envelope。
- 成功 approved／no-trade 與 completed risk-rejected envelope 的頂層 `evidence[]` 會精確映射 `RunResult.Evidence` 的 `path`、`sha256`、`replayed`；沒有有效 reference 的 invalid／runtime failure 維持空陣列。
- 所有成功證據皆標示 `runtime_mode: offline_rehearsal`、`operational_effect: none`、`new_risk: false`、`risk_access: false`、`broker_access: false`、`canary_eligible: false`；未提供任何真實市場、Risk、Broker、資料庫、網路、Automation、Paper 或 Live 存取。
- 證據 adapter 透過既有 `evidence.CanonicalJSON` 與 `evidence.PublishImmutable` 發布；在 cycle 仍為 `reconciled` 時先建立純函式預計 completed document、發布成功後才套用 completed。發布失敗保留 `reconciled` 與 `governance_pending: true`。
- EvidencePublisher 同樣為 runtime package unexported marker 所 sealed；`ImmutableEvidencePublisher` 與 CLI 共用 `ResolveOfflineEvidencePath`，直接 Runtime 呼叫亦只能將 filesystem evidence 寫入已解析的 `os.TempDir()` 下。Memory／failing-memory seam 不寫 filesystem。
- Audit evidence 保留 RFC3339 `at`、market frame、signals、aggregate weight、risk／receipt／reconciliation、cycle event sequence 與固定 offline assertions；execution receipt 不冒充 position reconciliation。

## Tests

- `& 'C:\Program Files\Go\bin\go.exe' test ./internal/runtime ./tests/runtime`：通過。
- `& 'C:\Program Files\Go\bin\go.exe' test ./...`：通過。
- `python -m unittest tools.common.tests.test_cli_contract_baseline`：通過（2 tests）。
- `git diff --check`：通過。
- Runtime public-interface tests：day 核准 fill、night 明確 no-trade、cross-midnight risk reject、加權衝突歸零、過期 Lease、risk bypass 保護、receipt mismatch、sink failure、immutable replay/conflict、訊號缺漏／重複／非預期／方向超界、context cancellation 與 ReplayConfig 依賴失敗；驗證 exact call order、Reconciled event、event sequence、evidence 讀回與 CallOrder defensive copy。
- CLI black-box tests：exit `0`、`5`、`2`、`6`，strict trailing JSON、`simulated_reconciliation` 缺漏／未知 nested field、輸出路徑拒絕、失敗 envelope 保留 reconciled safe result、非空安全 invalid metadata、stdout 單一 JSON envelope 與不可變證據重播／衝突；驗證成功／rejected 頂層 evidence 精確對應 data.evidence、第二次 replay 為 `true`，且 invalid／runtime failure 無 reference 時為空。
- direct Runtime tests：Immutable publisher 的 TempDir 成功路徑與 repository/general path 拒絕、不建立檔案；Evidence sink failure 僅透過 sealed failing-memory factory 注入。

## Blockers

- 無本任務 blocker。
- 依指示未 commit、未 push；既有工作目錄的其他 untracked artifacts 未修改。
- Review disposition：未新增 `--dry-run`。Frozen CLI 本身固定為 offline rehearsal，沒有 Risk／Broker／market／network／operational mutation；唯一 filesystem 寫入為受 Runtime resolver 強制限制的 temp immutable evidence。

## Handoff

- handoff_path: `workspace/handoffs/go-trading-runtime-phase-1a-integration.md`
- handoff_sha256: `SELF_HASH_EXCLUDED`
- next_step: `父 Thread 應驗證 Frozen write set、child handoff 與本整合 handoff 後，再依治理流程決定後續 fan-in、審查與版本控制動作。`
