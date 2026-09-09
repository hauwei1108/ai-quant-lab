# Risk CLI

Go TMF Policy 1.3 開倉以實際傳入的成本緩衝重算計畫損失，成本不得低於原 80 元基準。
已驗證的 Provisional Trial 必須由凍結資料契約傳入壓力成本與停損，且計畫損失不得高於 4,000 元；不能沿用一般 Qualified Trial 的 6,000 元上限。
固定策略仍使用原 80 元成本；提高成本緩衝不增加口數或損失上限，也不能繞過 Risk 拒絕。

Risk CLI 是確定性的強制關卡，不接受 Agent 覆寫，也不做投資判斷。

```text
risk health
risk evaluate --proposal <proposal.yaml> --context <task_context.yaml> [--automation-gate <workspace/automation/run-ledger/.../gate.json>] [--dry-run]
risk authorize-execution --proposal <proposal.yaml> --decision <decision_id_or_path> --context <task_context.yaml> --output <workspace/execution/authorizations/*.json> [--automation-gate <workspace/automation/run-ledger/.../gate.json>] [--dry-run]
risk simulation-capital --context <task_context.yaml> --snapshot <simulation-snapshot.json> --output <workspace/risk/simulation-capital/*.json> [--dry-run]
risk monitor --positions <snapshot.yaml> --context <task_context.yaml> [--dry-run]
risk explain --decision <decision_id_or_path>
risk stress-backtest --run <backtest-run.json> --execution-profile <profile.yaml> --mandate <mandate.yaml> --output <workspace/risk/stress/*.json> [--dry-run]
risk export-stress --stress <stress_id> --chunk <0-based_chunk_index>
```

在 Repository 根目錄以 `.\risk.cmd` 呼叫。

## 輸入

### Proposal 最低欄位

```yaml
proposal_id: proposal-001
task_id: paper-task-001
mode: paper
strategy:
  strategy_id: trend-001
  version: 1.0.0
  lifecycle_status: validated_candidate
order:
  product: TX
  contract: TXF202608
  action: Buy
  position_effect: Open
  quantity: 1
  price_type: LMT
  price: 45000
  time_in_force: ROD
  estimated_margin: 300000
account_snapshot: workspace/snapshots/broker.yaml
```

### Broker Snapshot 最低欄位

```yaml
snapshot_id: broker-snapshot-001
source_tool: broker
verified: true
as_of: "2026-07-23T09:00:00+08:00"
available_margin: 1000000
equity: 1200000
current_total_contracts: 0
daily_realized_pnl: 0
daily_unrealized_pnl: 0
active_stop_conditions: []
```

`as_of` 必須包含時區。Risk Tool 同時接受 JSON／YAML 字串及 PyYAML 解析出的 timezone-aware datetime；沒有時區的時間一律拒絕。

Snapshot 不得包含帳號、身分證、姓名或秘密。
標記 `test_fixture: true` 的 Snapshot 只允許 `test_only` Paper／Simulation；
不得用於一般任務或 Live。實際 Simulation 委託應使用
`broker simulation-snapshot` 產生的即時快照。

## 強制規則

- 缺少 Context 限額、策略驗證狀態或 Broker Snapshot 時預設拒絕。
- Proposal 的 task、mode 與 product 必須符合 Context。
- Context可引用版本化`risk_policy`；投資授權1.1、1.2與2.0分別使用`taiwan-futures-mandate-risk 1.1.0`、`1.2.0`與`1.3.0`，Risk Tool會驗證ID、版本與SHA-256。
- Policy 1.1 的開倉必須提供 `planned_loss_twd` 與 `protective_stop_price`，Risk Tool 會用限價、停損價、商品點值、口數及往返成本緩衝重新計算，不能只相信 Agent 聲明。
- Policy 1.1 同時強制帳戶高水位回撤；Snapshot 缺少 `account_high_water_mark` 即拒絕。
- Policy 1.2 延續 Policy 1.1 的停損與高水位要求，並強制以下分層狀態：
  - 單日損失達10,000元：`new_risk_blocked`，拒絕開倉但允許降低風險的平倉。
  - 單日損失達15,000元：`forced_pause`。
  - 單日損失達20,000元：`major_anomaly`，需要人類重啟。
  - 高水位回撤達20,000元：`warning`；達30,000元：`de_risk`；達40,000元：`major_anomaly`。
- Policy 1.2 開倉 Proposal 必須加入 `risk_qualification.overnight_position` 與 `weekend_position` 布林值。週末持倉必須為 `false`；隔夜為 `true` 時必須用 `overnight_stress_artifact` 綁定同策略、同商品且 `buffered_overnight_worst_loss` 通過的 Risk Stress。
- Policy 1.3保留Policy 1.2全部絕對上限，Paper與Simulation另接受`experimental_paper`。Agent可在硬上限內動態降低實際風險，但不得提高上限。
- Policy 1.3 開倉另要求 Context 的 `execution.opening_price_type` 為 `LMT` 或 `MKT`，且 Proposal 必須完全一致。現行 TMF Experimental Paper Context 固定為 `LMT`；不得用 MKT 繞過限價至停損的預定損失重算。
- Policy 1.3允許Portfolio Agent聲明週末持倉；`weekend_position=true`時`overnight_position`也必須為true，並綁定同策略、同商品且通過的隔夜壓力證據。
- `read_only_research`、`platform_validation` 等非交易模式永遠拒絕交易提案。
- 實盤必須在 Context 中具有 `live_trading_approved: true`。
- Risk 拒絕回傳 Exit Code 5，不得由 Agent 覆寫。
- 目前沒有活動 Automation Risk Binding；因此任何依賴 Automation Gate 的新增風險都由 Risk Tool fail closed。未來只有在明確 Task Context 與 Operational Release 建立新的活動 Binding 後，才可接受同週期、同排程、同契約且控制面為 `verified_active` 的 Gate；缺少、錯週期、錯契約或狀態不明一律拒絕。
- Risk Decision把Automation Gate SHA-256列為不可變Evidence；`authorize-execution`必須再次提供完全相同Gate，否則不得發行Execution Authorization。
- Decision ID 由 Proposal、Context、Snapshot 與風險政策雜湊產生；相同證據會得到相同結果。
- 非 `--dry-run` 會建立不可變 Decision Artifact：
  `workspace/risk/decisions/<decision_id>.json`

`risk monitor` 會重新強制驗證：

- Snapshot 必須由 Broker Tool 產生且標記 verified。
- Snapshot 時效不得超過 Context 的 `max_snapshot_age_minutes`。
- 目前總口數、當日已實現加未實現損益、目前保證金使用率及 active stop conditions。
- 任一檢查失敗即回傳不可覆寫的 rejected Decision；不能只靠盤前 Risk Approval 繼續持有。

`stress-backtest` 不批准策略或 Paper。它驗證既有 Backtest、Execution Profile、Investment Mandate 與 Market Artifact 雜湊，依實際明確契約 OHLC 模擬固定預定損失停損、保守跳空成交、TMF 點值、費用、保證金、高水位回撤與每日損失。Mandate 1.2 另強制歷史最差單日損失乘以1.25後仍不得超過15,000元，且回撤不得超過30,000元降風險線。停損後固定持有現金至原策略退出日，避免在同一原始部位中反覆重新進場；結果只能作為帳戶風險準備證據。

`export-stress` 是 AWS Development Risk Qualification Artifact 的唯讀取回介面。它只接受正式的
`stress-` 加 20 位十六進位 ID，只會在 `workspace/risk/stress/` 內尋找唯一且身分相符的 JSON。
輸出使用與 Backtest `export` 相同的 deterministic `gzip+base64` 分段及三層 SHA-256 驗證。
命令不接受來源路徑、不讀取秘密、不寫檔，也不批准 Paper、Risk、Broker 或 Live。

對回測明確標示零隔夜曝險且同日開平倉的Engine（目前包含`tx-prior-day-carry-intraday`、`tx-prior-day-price-shock-intraday-reversal`與`tx-foreign-positioning-global-intraday`），壓力測試使用實際執行Session證據模擬日內保護停損；收盤後零曝險時，隔夜1.25倍緩衝標記為不適用，但單日、單筆、回撤與保證金上限仍完整執行。外資定位Engine固定驗證完整TMFR1 08:46至13:45分鐘資料、同一交割月份、08:46 close進場、08:47起停損及13:45 close歸零；08:46棒內的進場前波動不得誤算為停損。

`tx-day-price-shock-night-reversal`使用同交易日夜盤`after_market`明確契約OHLC執行相同的停損壓力。Session內跨越曆日午夜不等於跨Session持倉；只要05:00後曝險為零，隔夜緩衝標記不適用，但日夜盤共用20萬元帳戶時，Risk必須使用Broker彙總Snapshot計算合併當日損益、口數與回撤。

### Monitor 冪等與產物雜湊

`monitor` 的 Decision ID 綁定 Context、Snapshot、Risk Policy 與完整檢查狀態。相同證據在同一檢查狀態內重播時，必須重用同一不可變 Decision；Snapshot 從 `current` 轉為 `stale`、從未來時間轉為有效，或其他檢查狀態改變時，必須建立新的 Decision。Snapshot 時效檢查保存固定的 `as_of`、`not_before`、`expires_at` 與狀態，不把每次呼叫的浮動分鐘數寫入不可變內容。

非 dry-run 的 `data.sha256` 必須直接由 `data.artifact` 的實際檔案位元組計算；不得以另一種 JSON 序列化結果代替落盤檔案雜湊。Run、Handoff 或 Report 引用該 Decision 時也必須使用這個實際檔案 SHA-256，供 `report audit` 驗證。

## Execution Authorization

- 只有不可覆寫且所有檢查均通過的 `approved` Risk Decision 可以發行。
- Proposal、Context、Risk Policy 與 Broker Snapshot 的 SHA-256 必須與 Decision 證據完全一致。
- 目前只支援 `paper` 與 `simulation`，不發行 `live` 授權。
- Context 必須設定 `execution_authorization_ttl_minutes`，允許 1 至 15 分鐘。
- Proposal 標記 `execution_forbidden: true` 時永遠拒絕。
- Authorization 直接封裝 Risk 核准的精確 order，Execution Agent 不得改方向、口數、價格或委託條件。
- 輸出只能位於 `workspace/execution/authorizations/`，且永不覆寫。
- `--dry-run` 驗證全部證據，但不建立 Authorization。

## Simulation Capital Ledger

- 只接受 `mode: simulation`、`test_only: true`、`status: active`。
- 初始虛擬資本由 Context 的 `simulation_capital.initial_equity` 指定，允許 100,000 至 10,000,000 TWD。
- 必須綁定 Broker Tool 產生的真實 Simulation Snapshot；不得修改 Snapshot 的零權益或零保證金。
- Ledger 只能寫入 `workspace/risk/simulation-capital/`，且不可覆寫。
- Proposal 必須以 `simulation_capital_ledger` 引用；Risk Decision 與 Execution Authorization 都會綁定 Ledger SHA-256。
- Ledger 明確標記 `live_usable: false`、`paper_usable: false`。

## Exit Code

| Code | 意義 |
|---|---|
| 0 | 核准或健康檢查成功 |
| 2 | 輸入或 Artifact 無效 |
| 3 | YAML 能力或政策不可用 |
| 4 | Snapshot 過期、損毀或證據不足 |
| 5 | Risk 拒絕或 Execution Authorization 不成立 |
| 7 | 不可變 Decision 或 Authorization 衝突 |
| 6 | 未預期錯誤 |
