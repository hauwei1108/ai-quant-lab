# Strategy CLI

## 研究處置狀態

`strategy research-disposition --id <id> --version <version> --status <retired|needs_evidence|watch|reference_only|promising_unqualified> --evidence workspace/research/cycles/<cycle>/conclusion.yaml --reason "具體原因" [--dry-run]`

只為 `idea`／`backtested` 且無 Portfolio 資格的版本，依現有研究結論追加研究處置與來源雜湊。原始 Candidate、stage、Qualification 與交易權限不變；相同內容冪等，狀態並行改變時拒絕覆寫。`list`／`show` 顯示研究處置，來源漂移時標記 `unknown`。此命令不能停用營運策略或授予 Paper／Live。

Strategy CLI 管理 Strategy Library、生命週期與凍結策略的原始 Signal Artifact。它不選策略、不配置資金、不執行風控，也不下單。

```text
strategy health
strategy register --file <candidate.yaml>
strategy list [--status <stage>]
strategy show --id <strategy_id> --version <version>
strategy evidence --id <strategy_id> --version <version>
strategy evaluate --id <strategy_id> --version <version> --data <product> --config <file> --as-of <date> [--purpose research|paper|live] [--market-regime <artifact>] [--session-evidence <artifact>] [--dry-run]
strategy shadow-fill --id <strategy_id> --version <version> --signal-artifact <workspace/signals/<date>/sig-*.json> --session-evidence <workspace/data/market/session-evidence/*.json>
strategy transition --id <strategy_id> --version <version> --to backtested --evidence <run_id>
strategy activate-experimental --id <strategy_id> --version <version> --qualification <qualification.yaml> [--dry-run]
strategy admit-provisional --id <strategy_id> --version <version> --admission <workspace/validation/provisional-paper/...json> [--dry-run]
strategy deactivate-experimental --id <strategy_id> --version <version> --to suspended|retired --reason <Agent理由> [--dry-run]
strategy recommend-live --id <strategy_id> --version <version> --assessment <verified-live-readiness.json> [--dry-run]
strategy record-validation --id <strategy_id> --version <version> --validation <validation_id> [--dry-run]
```

`idea → backtested` 必須提供內容相符的 Backtest Run。

`shadow-fill` 是影子帳本的唯讀成交模擬：讀一份既有的 `purpose=paper` Signal Artifact 與同日的營運 Session Evidence，把 Development 回測用的同一份成交程式（公股銀行／借券費率：`day_flat_fixed_stop_fill`；類股相對強弱：`_relative_minute_exit` 與開盤跳空濾網）套在近月分鐘 K 上，回傳 `fill.status` 為 `no_entry`、`filled`、`blocked`、`not_observed` 或 `not_supported`，以及進出價、出場原因與扣成本後的點數與元。Session Evidence 的 K 棒以起始分鐘標示，模擬前會平移成回測的結束分鐘標示（`label_convention: source_minute_end_label`）。它只委派 Backtest Runtime，不寫入策略狀態或 Signal Artifact，不選策略、不配置資金、不下單，也沒有 Risk、Broker 或 Live 權限。

`admit-provisional` 只將既有 `ops provisional-paper assess` 的 pending 准入登記到同版 Library／state；重算既有政策並核對候選、Development 結果摘要（`development` 或 2026-10-22 前的 `aws_development`）、Signal 與安全契約的 SHA、策略身分及一口／4,000 元上限。只能從未啟用的 idea／backtested 進入 provisional_paper，同一 admission 冪等，不改寫既有實驗／Live 策略。這不是正式 Qualification，也不啟用 Paper timers、Risk、Broker 或 Live。

此入口目前支援已批准的 13:43 主退出、13:44 備援與 0.70 最低信心；完整 hypothesis 參數必須相符。既有 Validation 拒絕不得重入。所有 Strategy 狀態寫入共用同一策略的作業系統鎖；另有寫入時立即拒絕，程序結束自動釋放，不留下鎖檔。

Validation Agent使用`record-validation`寫入正式結果。Mandate 2.0下，`backtested`或`validated_candidate`可由Validation Agent與Portfolio Agent引用完整Qualification，經`activate-experimental`進入`experimental_paper`；`rejected`或`needs_revision`不可進入。

Qualification 必須包含 `no_lookahead_or_recursive_bias: true` 閘門，以及 `bias_check: {artifact, sha256}` 指向 `backtest bias-check` 的結果；該結果必須是對 `baseline_run` 同一 Run ID 與 SHA-256 的 `passed`，否則以 `experimental_bias_check_not_passed` 拒絕。已啟用的狀態檔不受影響，但重新執行 `activate-experimental` 也要補這份檢查。

若 Backtest 在產生績效前發生完整性硬失敗，Validation CLI 可直接輸出 `rejected`。Strategy CLI 只在 Validation 為 `integrity_failure` 短路拒絕、包含雜湊相符的同策略 failed Run 且沒有績效時，允許從 `idea` 記錄拒絕；stage 保持 `idea`，`integrity_rejected_before_backtested=true`，且 Portfolio eligibility 必須為 false。其他 Decision 仍不可繞過 `backtested`。

- Library：`strategies/library/<strategy_id>/<version>.yaml`
- 狀態：`strategies/state/<strategy_id>/<version>.json`
- 重複登錄相同內容為冪等。
- 相同 ID／版本但內容不同時拒絕覆寫。
- Research Agent 只能登錄 `idea`。
- Candidate Schema v3 必須包含 `strategy_role`、版本化 `regime_spec` 與 `regime_eligibility`，聲明策略角色、適用／禁止狀態、退出規則、最低信心與現金退路。
- v3 的 `strategy_role` 只能是 `return_seeking`、`regime_specialist` 或 `hedge`。
- 自主研究的既有 Schema v4 Candidate 可讀取與稽核；新的自主研究 Candidate 使用 Schema v5，另須指定已登錄 `engine_id`、Research Lineage、Hypothesis Fingerprint、Trial Governance 與 Regime 覆蓋率 Evidence。
- Schema v5 的 `research_coverage` 必須事前聲明至少 12 個適用 Regime 觀察，並引用 `backtest coverage` 產生、位於 `workspace/research/cycles/` 的不可變雜湊 Evidence。`tx-day-price-shock-night-reversal` 必須額外聲明並證明同一明確 near 契約的完整日盤 OHLC、同交易日夜盤 open／close、到期安全與夜盤後歸零；交集樣本不得少於合格 Regime 樣本。跨 Session Engine 仍拒絕 `research_coverage_session_intersection_unsupported`。Evidence 的 Candidate 覆蓋率輸入指紋、門檻與達標結果必須完全一致；不足時拒絕登錄。
- `tx-taiwan-total-turnover-participation-bull-continuation-intraday` 的登錄只接受 Bull-long Profile：
  事件總數與多方門檻皆為 120、空方門檻與實際空方事件皆為 0，`recent_oos_1`／`recent_oos_2`
  各至少 40。Candidate Profile、兩段窗口、Artifact 內的門檻、事件數與空的 `failed_gates` 必須完全
  對應；任一不一致都拒絕登錄。這只建立 `idea`，不執行績效或產生交易效果。
- `tx-prior-day-failed-breakout-sideway-reversal-intraday` 的登錄只接受凍結的 TX 同契約假突破
  Profile：總事件至少 120、多方與空方各至少 30，`recent_oos_1`／`recent_oos_2` 各至少 40。
  Candidate 與 Coverage Artifact 的邊界比較、窗口、門檻、事件數合計及空的 `failed_gates` 必須完全
  一致；任一方向或任一窗口不足就拒絕。登錄只建立 `idea`，不代表績效合格或取得交易權限。
- `tx-prior-day-range-contraction-sideway-reversal-intraday` 的登錄只接受凍結的 TX 同契約區間收縮
  Profile：總事件至少 120、多方與空方各至少 30，`recent_oos_1`／`recent_oos_2` 各至少 40。
  Candidate 與 Coverage Artifact 的收縮比較、方向、窗口、事件數合計、SHA 與空的 `failed_gates`
  必須完全一致；任一不足或被改寫都拒絕。登錄只建立 `idea`，不代表績效或交易權限。
- `txo-oi-strike-magnet-sideway-reversion-intraday` 的登錄只接受凍結的 TXO 最近月履約價未平倉磁吸
  Profile：距到期5–20日、至少10個同時有Call與Put的履約價、唯一最大Call＋Put未平倉履約價、
  與TX距離至少0.5%、Sideway Low／Normal朝magnet方向。總事件至少120、多空各至少30，
  `recent_oos_1`／`recent_oos_2`各至少40；Candidate Profile、Artifact事件數、窗口、SHA與空的
  `failed_gates`必須完全一致。登錄只建立`idea`，不代表績效、Signal或Paper資格。
- `tx-taiwan-securities-lending-fee-crowding-sideway-rebound-intraday` 的登錄只接受凍結的四碼證券借券
  成交量加權費率、跨股票中位數、prior-only 70% 分位與 Sideway Low／Normal 多方 Profile；總事件
  至少100、`recent_oos_1`／`recent_oos_2`各至少40、空方固定為0且 `failed_gates` 必須為空。
  登錄只建立 `idea`，不代表目前 Edge、Qualification、Paper 或交易權限。
- `tx-twse-sector-five-day-leadership-sideway-continuation-intraday` 的登錄只接受凍結的 TWSE 官方電子／
  金融五觀察累積領先 Profile：總事件至少 120、多方與空方各至少 30，`recent_oos_1`／
  `recent_oos_2` 各至少 40。Candidate 與 Coverage Artifact 的五日規則、Sideway 延續方向、窗口、
  事件數、SHA 與空的 `failed_gates` 必須完全一致；登錄只建立 `idea`，不代表績效或交易權限。
- Schema v4 的 `tx-directional-carry` Candidate 必須完整聲明引擎既有的分位對稱、歷史資料隔離、到期安全及明確持有契約等 `parameter_constraints`；缺漏時在登錄前拒絕。
- Schema v4 的 `tx-prior-day-carry-intraday` Candidate 除分位對稱、歷史資料隔離與到期安全外，必須聲明次一完整日盤、收盤強制歸零，以及損益只使用訊號日明確near契約的執行日open／close。
- Schema v4 的 `tx-prior-day-price-shock-intraday-reversal` Candidate 必須聲明衝擊分位與ATR只使用訊號日前合格觀察、正衝擊次日做空與負衝擊次日做多、到期安全、換月現金、次一完整日盤、收盤強制歸零，以及損益只使用訊號日明確near契約的執行日open／close。
- Schema v4／v5 的 `tx-prior-day-session-feature-intraday` Candidate 只能登錄一種固定素材與固定順勢／反轉方向，並在每個適用 Regime 事先固定允許 `long`、`short` 或兩者；空集合與其他值一律拒絕。Candidate 另須聲明 rolling reference 排除當日與未來、換月或到期不安全時現金，以及次日日盤 open-to-close 後歸零。此 Engine 只供 `backtest run` 研究，不受 `evaluate` Signal Runtime 支援。
- Schema v4 的 `tx-day-price-shock-night-reversal` Candidate另須聲明同交易日完整日盤訊號、同一明確near契約夜盤15:00至次日05:00執行、允許Session內跨曆日午夜但禁止跨過05:00、禁止週末持倉，以及缺少夜盤明確契約open／close時完整性失敗。
- Schema v4 的 `tx-day-price-shock-cross-session-reversal` Candidate必須聲明同一明確near契約自夜盤15:00持有至下一完整日盤、週末與長假不進場、05:00至08:45停損不可執行且跳空穿越時以下一日盤open保守成交、分段損益歸因及下一日盤收盤歸零。
- 每個自主研究週期最多 15 個 Idea Brief、最多 2 個正式 Candidate；選擇必須在查看該次新回測結果前完成。
- 已看過家族或完整 Library 歷史結果者，不得把重用的相同歷史資料標成獨立驗證，只能標記 `exploratory_only` 或 `prospective_required`。
- `strategy list` 會回傳 Schema、Engine、Family 與 Evaluation Use，供 Agent 去重與治理。
- 舊版 Candidate 可讀取與稽核，但新的自主研究應使用 Schema v5。
- CLI 不執行歷史績效回測、不做 Portfolio 決策、不批准策略。
- `evaluate`接受`experimental_paper`、`validated_candidate`以上策略，目前支援`tx-directional-carry`、`tx-prior-day-carry-intraday`、`tx-prior-day-price-shock-intraday-reversal`、`tx-day-price-shock-night-reversal`、`tx-day-price-shock-cross-session-reversal`與`tx-foreign-positioning-global-intraday`。
- `research` 可使用 trailing-only Regime 證據，但產物固定標記 `portfolio_decision=false`、`risk_approved=false`、`execution_authorized=false`。
- `paper`／`live` 必須提供同日 Market Agent Regime Artifact；信心不足、Regime 不適用或 uncertain 時，effective signal 固定為 `flat`。
- `paper`接受`experimental_paper`以上且`portfolio_eligible=true`的策略；`live`仍只接受`live`，Experimental Paper不能藉Signal Runtime取得Live權限。
- `show`若策略以Mandate 2.0 Qualification進入Experimental Paper，會另外輸出`lifecycle_interpretation`與警告，區分原始Candidate的歷史資料限制、目前Paper授權及沒有Live效果；不修改不可變Candidate。
- Experimental Paper Qualification必須引用SHA-256相符的Context、Mandate、基準與現實成本Backtest及`account_limits_passed`帳戶壓力測試；Tool驗證證據，策略是否值得啟用仍由Agent判斷。
- Agent可用`deactivate-experimental`自主暫停或退役策略；理由寫入歷史，不能覆寫既有Qualification。
- Validation Agent與Portfolio Agent只有在`report live-readiness`輸出已驗證、六領域Evidence全數綁定SHA-256且決策為`recommend_first_live`時，才可用`recommend-live`把策略標為`live_eligible`。這只建立首次Live建議，不會入金、開啟Live Context或送出券商委託；第一次Live仍須人類明確批准。
- Signal Artifact 保存於 `workspace/signals/<as-of>/<signal_id>.json`，相同證據與規則冪等，不同內容不得覆寫。
- `--session-evidence`只允許Paper／Live營運訊號；Research會拒絕。現行只批准
  `tx-day-price-shock-night-reversal`使用受治理的Shioaji完整日盤證據。
- `tx-foreign-positioning-global-intraday` 的 Agent Signal 只決定盤前方向並附上開盤安全條件；Go Runtime 以 08:46 已完成第一根一分鐘 K 棒做最後縮減式檢查。這份開盤觀察不是 Strategy `--session-evidence`，任何不一致只會變成空手。
- `evaluate` 透過 Backtest Signal CLI 執行凍結狀態機；Strategy Tool 本身不重寫策略數學。
- `evaluate --purpose research`維持凍結Config期間硬閘門；`paper`／`live`在既有生命週期、Portfolio資格及同日Market Regime閘門通過後，會向Backtest Signal Runtime明確請求前瞻`as-of`延伸。延伸只讀取Config `end_date`之後、截至`as-of`的新完整市場資料，不修改Config、參數或歷史證據；Signal Artifact會保存日期契約與市場資料截止日。
