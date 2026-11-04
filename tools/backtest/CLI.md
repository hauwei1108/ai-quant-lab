# Backtest CLI

## 持久研究試驗摘要

Development 的 `backtest run` 將成功與完整性失敗 Run 的最小摘要追加至 `/var/lib/aiql/research-trials.sqlite3`，與可丟棄的回測明細分開。它不寫 Paper／Live 資料庫、不改策略狀態。保存失敗會明確失敗回報，既有 Run 不覆寫。本機探索預設不建立永久 SQLite；`--trial-ledger <path>` 只用於有界、工作後移除的 QA。

- `backtest trial-history --import-existing [--dry-run] [--trial-ledger <QA path>]`：匯入目前仍存在的 Run 摘要，不重跑回測、不修改來源。
- `backtest trial-history --run <reference-run> --as-of <ISO-8601 with timezone> [--trial-ledger <QA path>]`：跨版本查同一家族、同期間、商品與成本條件的已記錄試驗。
- `backtest readiness ... [--trial-ledger <QA path>]`：優先使用持久摘要；缺少紀錄庫時，只揭露仍存檔案的局部歷史。查詢切片與雜湊封存在 Readiness 結果內。

匯入不能補造已遺失試驗，也不能證明試驗互相獨立。`historical_coverage_complete=false` 時 DSR 為 `null`，沿用既有 `needs_prospective_evidence` 語意；可另看 `conditional_dsr_on_recorded_runs` 作診斷，但不得把它當作完整多重試驗校正。這不改變既有 Experimental Paper 五條安全線或舊資格結論。

## Lookahead／Recursive Bias Check

`backtest bias-check --run <run_id>` 仿照 Freqtrade 的 lookahead-analysis 與 recursive-analysis，把引擎當黑盒子重跑，只比對 `period_log` 每日的 `position`、`held_contract`、`contract`、`candidate_position_before_regime`。重跑在記憶體內進行，不寫 Run Artifact，也不記入試驗紀錄庫，所以不影響 DSR 的試驗數。

1. 重現：原 Config 重跑一次，`input_fingerprint` 與每日決策必須和已存 Run 完全相同；否則 `inconclusive`，不做後續重跑。
2. Lookahead：在第一季之後的部位變化日中平均挑最多 `--max-cuts` 個切點 T，以 `end_date`（與 `evaluation_end_date`，若有）設為 T 重跑；T 以前（含 T）任何決策不同即 `failed`。
3. Recursive：`start_date` 往後移 `--start-shift-days` 個日曆天（不得到達評估期起點）重跑；最後 `--tail-observations` 筆決策不同即 `failed`。Config 的暖機期短於平移天數（例如 TMF 2024-07-29 上市隔日就開始評估的 Run）時，平移會進到評估期，這時改成 `start_date` 與 `evaluation_start_date` 一起往後移（仍不得到達尾段起點），只比對尾段；結果項多一個 `evaluation_window_shifted: true`。問題不變：尾段決策不得依賴前面有多少歷史。
4. 任何重跑失敗、沒有可切的決策變化、或沒有任何起點平移能檢查時為 `inconclusive`。只有全部通過才是 `passed`。

Engine 可在 `period_log` 某列標 `undecidable_at_data_end: true`，表示該日的決策需要下一個交易日的日曆（例如「今天是否為月末最後一個交易日」）；lookahead 探針只在該列正好是截斷日（探針資料的最後一日）時把那一天排除比對並寫進 `undecidable_at_data_end_excluded`，其他日期即使有標記仍照常比對。結果寫入 `workspace/validation/bias-checks/<bc-id>.json`，不可覆寫，綁定 Run ID 與 Run SHA-256。`strategy activate-experimental` 只接受對 Baseline Run 本身、結論為 `passed` 的檢查。限制：只截斷受 Config 日期限制的輸入；同一決策日內用到當日收盤決定當日部位的情況抓不到，仍靠各引擎 Golden Test。檢查本身不授予 Qualification、Paper、Risk、Broker 或 Live 權限。

## 小型政策比較

`backtest compare-policies --plan <yaml> --dataset <json>` 比較同一組原始交易機會下的 baseline、simple_rule 與 small_model 預測。Plan 固定 `mode: research`、`qualification_authority: false`、三個 policy 名稱、`minimum_paired_observations`、`round_trip_cost_points` 與 `point_value_twd`。每筆機會提供唯一 `opportunity_id`、`features_as_of`、`decision_at`、`outcome_at`、`model_training_end`、固定策略的 `gross_pnl_points`，以及三個 policy 的布林 `selected`。

`backtest regime-selection-diagnostic --plan <yaml> --output <json>` 對事前凍結的 TMF Regime 選擇研究，比較 TMF-native 與 TX-derived 的相同 v1 門檻。它只使用已完成日資料，輸出 determinate Coverage、兩來源標籤一致率、轉換／停留診斷，以及 TX-derived 標籤對下一完整 TMF 日盤報酬、範圍與方向效率的分組效果。命令不計算策略 PnL、不產生 Signal，也不修改活動 Regime、Paper 名單或 Live 權限。

`backtest prepare-regime-policy-comparison --research-plan <yaml> --comparison-contract <yaml> --run <bt-id> --mechanism trend_continuation|sideway_reversal --round-trip-cost-points 12|16 --output-dir <cycle-path>` 只接受已通過來源 Coverage／一致率、版本化公式與完整 `opportunity_log`，建立相同原始機會下的 ungated baseline、現行硬 Regime 與凍結連續分數資料。任何原始特徵缺漏會整批失敗為不可衡量，不得省略機會；Run 未涵蓋契約窗口也會拒絕。它會綁定成本、來源雜湊及時間窗口，再交給 `compare-policies`；結果只供探索，不授予 Strategy、Paper 或 Live 資格。

Plan 的 `source_bindings` 必須以相對路徑與 SHA-256 綁定四份 JSON：`opportunity_universe`（完整機會集合）、`feature_spec`（一至三個數值特徵）、`simple_rule`（單一門檻）及 `small_model`（`linear_score`、固定係數、截距、門檻與訓練截止時間）。Dataset 的機會、時間、損益與特徵必須符合來源，程式會重新計算規則與模型選擇，拒絕偽造預測或事後刪除機會；格式範例見 `tools/backtest/tests/test_policy_comparison.py`。

資料必須先於決策、模型訓練必須早於被比較的決策。缺來源或預測時整組回報 `not_measurable`。輸出交易次數、成本、淨損益、回撤、移除最佳機會後損益與相對 baseline 的差額。來源雜湊只證明檔案一致，歷史凍結時間尚無外部佐證，故 `freeze_timing_externally_attested=false`；結果只供探索，不能據此宣稱樣本外優勢。工具不自行訓練或替 Agent 選模型，也不授予策略、Paper 或 Live 資格。

Backtest CLI 執行已明確凍結的正式策略或研究假說；Tool 本身不提出假說、不調參數、不宣告策略合格。

Candidate Schema v4／v5 可用獨立 `strategy_id` 搭配既有 `engine_id`。Engine 只執行確定性數學，不因新 ID 改變規則；Backtest Artifact 會同時保存 Strategy ID、版本與 Engine ID。這允許 Research Agent 建立可追蹤的新假設／版本，而不必把投資判斷寫進 Tool。

TMF sector-relative 的凍結 `0.1.1` Hypothesis 可在既有 `backtest run` 設定 `earlier_exit_at: "13:43"`。
它保留日線入場假設與原條件，以完整分鐘資料重算停損及期限前最後一棒 close 的退出代理，並配對 13:45 的同一代理方法；不宣稱已模擬前瞻 LMT 成交或新 OOS。
完整分鐘 open／high／low 必須與日線精確相等，且不得改變全日是否觸及 380 點停損的判斷；缺日、價格基礎或停損邊界不一致即拒絕，不刪除失敗樣本。兩個來源的最終 close 不用於提前退出代理，分別保存價格與差額；差異原因保持 UNKNOWN，不宣稱來源相同。
本分支要求重現已公布的 33 筆／方向數／成本後摘要，保存新日期方向指紋；舊 raw 不可用時只稱摘要重現，不冒充精確原樣本身分。

```text
backtest health
backtest fingerprint --engine <engine_id>
backtest coverage --candidate <未登錄_schema_v5_candidate.yaml> --data <product> --config <file> --output <workspace/research/cycles/.../coverage.json>
backtest regime-coverage --plan <frozen_market_research_plan.yaml> --output <workspace/research/cycles/.../coverage.json>
backtest regime-diagnostic --plan <same_frozen_plan.yaml> --coverage <passed_coverage.json> --output <workspace/research/cycles/.../diagnostic.json>
backtest drift-coverage --plan <frozen_research_method.yaml> --output <workspace/research/cycles/.../coverage.json>
backtest drift-diagnostic --plan <frozen_benchmark_plan.yaml> --run <bt-id> --output <workspace/research/cycles/.../diagnostic.json>
backtest run --strategy <id> --version <version> --data <product> --config <file>
backtest run --hypothesis-file <frozen_research_hypothesis.yaml> --data <product> --config <file> [--minute-source shioaji|finmind-tick]
backtest signal --strategy <id> --version <version> --data <product> --config <file> --as-of <YYYY-MM-DD> [--allow-prospective-as-of] [--session-evidence <artifact>]
backtest compare --runs <run_id,run_id,...>
backtest portfolio-compare --runs <run_id,run_id,...> --plan <multi_strategy_assessment.yaml>
backtest result --run <run_id>
backtest exit-reasons --run <run_id>
backtest retail-gates --run <run_id> [--stress-run <run_id>] [--in-sample-run <run_id>] [--planned-loss-twd 4000]
backtest export --run <run_id> --chunk <0-based_chunk_index>
backtest validate --run <run_id> --plan <validation_plan.yaml>
backtest readiness --run <enriched_run_id> --validation <validation_id> --plan <paper_readiness_plan.yaml>
backtest bias-check --run <run_id> [--max-cuts 12] [--start-shift-days 30,90] [--tail-observations 60]
```

`drift-coverage` 是研究方法專用的唯讀計算器：它只能讀取一份凍結的市場結構變質計畫與資料範圍本身不跨過封存終點的不可變 TX／US-RISK Snapshot。輸出只統計需要空手的市場結構變質日期；不計算 PnL、不預測方向、不調整部位，且不會產生 Signal、Strategy、Paper、Risk、Broker、Automation 或 Live 效果。

`drift-diagnostic` 只會把一份凍結 Benchmark Run 的既有 round trip 依進場日期標記為「市場變質」或「穩定」。它比較兩組原始交易的既有 PnL，絕不刪除交易、重算過濾後策略、改寫 Benchmark 規則或影響任何 Strategy／Paper。

`regime-coverage` 與 `regime-diagnostic` 只接受凍結的
`txo-implied-realized-trend-efficiency-regime@0.1.0` Market Research Plan。Coverage 使用15–45日
最近月 ATM Call＋Put implied-move，除以依Market CLI同公式計算的TX 20日年化實際波動再按到期天數
縮放，並以prior-only 252／126筆linear-interpolation p20／p80分組；它只輸出完整ratio、high／low
與兩段窗口筆數，不輸出outcome數值。只有所有Coverage門檻通過且Plan、Config、Hypothesis、資料與
Coverage SHA完全相符時，Diagnostic才會輸出high／low下一日盤directional efficiency與normalized
range的中位數差。兩個命令都禁止策略報酬、PnL、成本、勝率、Sharpe、方向、部位與Signal，也不會
建立Strategy、Paper、Risk、Broker、Automation、Deployment或Live效果。

`exit-reasons` 是已完成 Run 的唯讀出場原因統計（對應 Freqtrade 的 Exit Reason Stats）。它讀取 `round_trip_log`（沒有時才用 `trade_log`），依每筆往返交易既有的 `exit_reason` 分組，輸出筆數、佔比、勝／平／負、勝率，以及 `net_pnl_points` 的合計、平均、最佳與最差；Run 的 `parameters.point_value_twd` 存在時另列每口新台幣合計。沒有記錄原因的交易歸入 `UNKNOWN` 並標 `exit_reason_complete=false`；任何一筆缺少有限數值 `net_pnl_points` 則整批以 `net_pnl_missing` 拒絕，不補值。輸出也核對筆數是否等於 `metrics.round_trips`。命令不重算價格、不篩選交易、不寫檔，也不改變 Strategy、Paper、Risk、Broker 或 Live 狀態。

`retail-gates` 是已完成 Run 的唯讀散戶七關評估（Owner 2026-10-30，改自 crypto-quant-lab `research/validation_gates.json`；判讀見 `.claude/skills/strategy-research/references/backtest.md`「散戶七關」）。`--run` 是受評的樣本外 Run，`--stress-run` 是同一 Engine、加壓成本的 Run，`--in-sample-run` 是同一 Engine 的樣本內 Run；三者都必須是已完成的正式 Run ID，Engine 不同則以 `engine_mismatch` 拒絕。擋人的四關是往返數（≥12 `passed`、8～11 `thin_evidence`、<8 `failed`）、淨損益 >0、加壓成本淨損益 >0、拿掉最大贏家後淨損益 >0；只揭露的四關是 Profit factor ≥1.1、最大回撤（點數、每口新台幣、以 `--planned-loss-twd` 為單位的次數）、每日淨損益 bootstrap 95% 信賴區間下限 >0（1 萬次、seed 42）、樣本外÷樣本內 Sharpe ≥0.3。沒有提供的 Run 對應關卡為 `not_observed`。`verdict` 是 `passed`、`passed_thin_evidence`、`failed` 或 `incomplete`（擋人關卡有 `not_observed`），只由擋人關卡決定。每日數列依 `exit_date`（或 `exit_timestamp`、`exit_at` 前 10 字元）加總；任一筆缺日期時改以每筆往返計算並警告。任何一筆缺少有限數值 `net_pnl_points` 則以 `net_pnl_missing` 拒絕。命令不重算價格、不篩選交易、不寫檔，也不授予 Strategy、Paper、Risk、Broker 或 Live 資格。

`export` 是 Development Qualification Artifact 的唯讀取回介面。它只接受正式的
`bt-` 加 20 位十六進位 Run ID，只能讀取 `workspace/backtests/runs/` 內身分相符且
`execution_status: completed` 的 JSON。輸出是固定 12,000 字元分段的 deterministic
`gzip+base64`，每段包含原始檔 SHA-256、完整編碼 SHA-256、分段 SHA-256、分段序號與總段數；
重組後必須核對原始檔 SHA-256。命令不接受來源路徑、不讀取秘密、不寫檔，也不改變 Strategy、
Paper、Risk、Broker 或 Live 狀態。

`tx-intraday-mechanism-research` 只接受凍結 Research Hypothesis；訊號只使用已完成的一分鐘 K 棒，下一分鐘開盤才進場，並固定使用初始停損、只收緊的追蹤停損、每日最多兩次往返、訊號重置、震盪過濾與日盤收盤歸零。已完成夜盤資料只可作為盤前背景，策略不得持有夜盤部位。此 Engine 不支援 Signal、Paper、Risk、Broker 或 Live。

`tx-global-risk-night-response-intraday` 只接受凍結 Research Hypothesis。既有機制使用完整的 `SP500`、`NASDAQCOM`、`VIX` 美國日收盤交集，以及相同美國日期完成的 TX 夜盤，最多在下一個 TX 日盤開盤建立一口方向部位並於同日日盤收盤歸零。`regime_shock_flip_opening_confirmation` 機制則只接受單一 Bull-short 或 Bear-long Specialist：美股與完整 TX 夜盤都必須是各自 prior-only 252 筆歷史的前 20% 同向強波動，方向必須反對前一完整 TX 日盤 Regime；日盤前 30 根完整一分鐘 K 棒還必須維持同向並收在完整夜盤高低點之外，才於下一根 K 棒 open 進場。持有後若一分鐘 close 回到夜盤區間，於下一根 open 退出；若先反向穿越開盤 30 分鐘區間 0.50 倍的緊急停損則保守停損；不設停利且最晚日盤收盤歸零。美股資料缺漏、日期過舊、夜盤缺漏、Regime 不符、盤中未確認、日夜盤契約不一致或到期安全性不確定時保持空手。此 Engine 只供研究；不支援 Agent Signal、Go Runtime、Paper、Risk、Broker 或 Live。三個美國收盤值能否在每個臺灣日盤前穩定取得仍為 `UNKNOWN`。

`tx-regime-transition-intraday` 只接受凍結 Research Hypothesis，且只使用交易日前三個已完成日盤的 `tx-daily-two-dimensional` Regime 標籤。若方向依序為「不是 Bull、Bull、Bull」，下一個完整 TX 日盤開盤做多；若依序為「不是 Bear、Bear、Bear」，則開盤做空。三天中任何方向或波動標籤為 `uncertain`、執行日主力契約已改變、契約到期不安全或明確契約價格缺漏，都不建立部位。每次最多一口、同日日盤收盤歸零，不讀取執行日尚未完成的 Regime，也不重複交易持續不變的 Bull／Bear 狀態。此 Engine 只供研究；不支援 Agent Signal、Go Runtime、Paper、Risk、Broker 或 Live。

`tx-trend-following-full-session-fixed-stop` 是 Coverage-only 多日狀態機。它只接受已凍結的TX／TMF
Bull slow `0.2.0` drafts：完成日Bull且SMA20>SMA120後，下一個可交易Session open以同一明確契約
進場；固定1,200點停損在日夜盤有效，Session開盤已越過停損時使用open，否則low touch只計為stop
可評估；Regime、均線、20日持有、到期或主力契約改變在日盤完成後，下一個Session open退出。停損
後必須先看到Regime或均線reset，才允許新episode。Coverage只計完整episode、normal／gap stop、
planned-loss overrun、reset/rearm、缺Session與樣本末持倉，不計return、PnL、成本、勝率、Sharpe或
Signal。此Engine不支援`run`、Strategy registration、Paper、Risk、Broker、Automation、Deployment
或Live。

`tx-dealer-hedging-pressure-intraday` 只接受凍結 Research Hypothesis。它以 FinMind 前一完整日的
自營商 TX 期貨成交淨流量與 TXO 買權減賣權方向流量為輸入；兩者必須方向相反，期貨流量絕對值
達到只用前 252 筆、至少 126 筆計算的 70 百分位。Bull 中還要求期貨流量為負、選擇權方向流量
為正且 TX 當日下跌，次一完整日盤做多；Bear 使用完全相反條件做空。契約改變、到期不安全、
日期跳空、其他 Regime 或資料缺漏都保持現金；每次最多一口並於同日日盤收盤歸零。此 Engine
只供歷史探索，不支援 Signal、Go Runtime、Paper、Risk、Broker、Automation、部署或 Live。

`tx-foreign-positioning-global-intraday` 的歷史探索接受凍結 Research Hypothesis；正式 Signal 則必須使用已登錄且通過生命週期閘門的凍結 Strategy。外資 TX 期貨淨部位與其
日變化必須同方向，且兩者絕對值都達到只用過去一年資料計算的門檻；美國市場或外資 TXO 部位依
假說提供確認。執行固定使用前一個已完成 TX 夜盤的相同明確契約，在下一個日盤開盤進場，遇凍結
波動停損或日盤收盤即歸零，每日最多一個 round trip。資料過舊、跳空歷史或停損歷史不足、開盤
已沿訊號方向跳空過大、契約到期不安全時保持空手。Signal 只用執行日前已完成的資料決定方向，
並輸出明確契約、前收盤、凍結跳空上限與保護停損距離；不讀取執行日收盤。Go Runtime 只在
08:46 收到已完成的第一根日盤一分鐘 K 棒後，檢查契約、新鮮度與方向性跳空；失敗只能把方向降為
空手，不能建立或反轉部位。這項支援本身不授予 Paper、Risk、Broker 或 Live 權限。

歷史 `run` 預設只輸出 Regime 歸因，不以歸因結果篩選、增加、取消或改變交易。每個執行日只使用前一個已完成日盤的版本化 Regime 標籤；執行日尚未完成的收盤資料不得參與分類。`period_log` 與 `round_trip_log` 保存 Regime 日期、方向、波動狀態與進場前已知旗標，`regime_evidence.by_regime` 分列觀察數、往返交易數、方向別交易與淨損益、勝率、最佳交易及移除最佳交易後損益；歷史不足時標為 `uncertain`，不得人工補猜。

凍結 Research Hypothesis 可另外明確設定 `parameters.regime_gate_enabled: true`、`regime_attribution_lag: prior_completed_day` 與 `regime_eligibility`，使同一歷史 `run` 只允許事前聲明的 Regime 與方向；不符合、方向衝突、缺漏或 `uncertain` 一律保持現金。輸出會保存 Gate 前候選訊號與被阻擋數，Coverage 也使用相同的前一完成日邊界。未設定 Gate 的既有 Strategy 行為不變；此 Gate 仍是研究專用，`signal` 會明確拒絕，且不產生 Strategy、Paper、Risk、Broker、Automation 或 Live 權限。

`tx-large-trader-open-interest-intraday` 只接受凍結 Research Hypothesis。它使用期交所前一個已完成報告日的 TX 期貨與 TXO 選擇權大額交易人未沖銷部位，依凍結假說測試水位、日變化、期貨與選擇權一致性，以及完整夜盤反應是否確認或否決訊號。夜盤只可作為下一日盤的資訊；進場固定為次一完整 TX 日盤 open，最晚同日日盤 close 歸零，每日最多一個 round trip。資料缺漏、日期跳空、契約到期不安全或所需歷史不足時保持空手。此 Engine 只供研究，不支援 Agent Signal、Go Runtime、Paper、Risk、Broker 或 Live。

`tx-market-open-interest-intraday` 只接受凍結 Research Hypothesis。它比較前一完整 TX 日盤最大成交量明確契約的價格變化，以及同一契約相對前一完成日的全市場未平倉量變化，測試新部位建立後延續、部位退場後反轉，及完整夜盤是否確認或否決日盤方向。缺少未平倉量、換約、日期跳空或到期不安全時保持空手，不替換契約或補值。夜盤只作為次日日盤資訊；每次部位固定在次一日盤內歸零。此 Engine 只供研究，不支援 Agent Signal、Go Runtime、Paper、Risk、Broker 或 Live。

`tx-market-wide-options-sentiment-intraday` 只接受兩條已凍結的 TXO Put/Call 假說，不提供公式語言或參數搜尋。第一條以過去最多 252 筆、至少 126 筆未平倉量比的 20/80 分位測試反轉；第二條以成交量比與未平倉量比各自的 prior-only percentile rank 差，固定使用 ±0.40 測試反轉。訊號只使用前一完整交易日，下一完整 TX 日盤 open 進場、close 歸零，一次最多一口並扣除固定 12 點來回成本。換約、到期不安全、資料缺漏或衝突時保持現金。歷史逐日公布時間為 `UNKNOWN`，所以結果強制標記不可 Qualification、不可進 Paper；此 Engine 不支援 Agent Signal、Go Runtime、Risk、Broker、Automation、部署或 Live。

`tx-twse-market-breadth-intraday` 只接受兩條已凍結的 TWSE 股票市場廣度假說。廣度固定為上市股票上漲家數除以上漲與下跌家數總和，門檻只用訊號日前最多 252 筆、至少 126 筆觀察的 20/80 分位。第一條測試極端廣度與 TX 同方向時的次日延續；第二條測試極端廣度與 TX 方向相反時的次日反轉。訊號日收盤完成後，部位只存在於下一完整 TX 日盤 open-to-close，扣 12 點來回成本並收盤歸零。換約、到期不安全、資料缺漏或股票口徑不符時保持現金或拒絕。此 Engine 只供研究，不支援 Signal、Paper、Risk、Broker、Automation、部署或 Live。

`tx-taiwan-four-digit-breadth-intraday` 只接受兩條 2026-08-21 事前凍結的混合市場 Regime
專用假說。資料 universe 固定為 FinMind 每日全市場資料中代碼符合 `^[1-9][0-9]{3}$` 的證券，
明確混合上市、上櫃、興櫃與 TDR，不使用目前股票清單回填歷史市場別，也不得冒充
`TWSE-BREADTH`。順勢假說只允許 Bull-long／Bear-short；背離反轉只允許 Sideway Low／Normal
雙向交易。訊號使用已完成日的廣度、TX 與 Regime，下一完整 TX 日盤 open-to-close，固定收盤歸零。
此 Engine 只供探索，不支援 Signal、Paper、Risk、Broker、Automation、部署或 Live。

`tx-taiwan-foreign-buy-breadth-intraday` 只接受事前凍結的外資買賣家數 Regime 專用假說。
資料固定為 FinMind `TaiwanStockInstitutionalInvestorsBuySell` 中代碼符合 `^[1-9][0-9]{3}$`
且 `name=Foreign_Investor` 的列，以每檔 `buy-sell` 正負計算淨買超與淨賣超家數；其他法人、
外資自營商、零淨額及目前股票清單都不進入方向廣度。只允許 Bull-long／Bear-short，訊號使用
已完成日的外資廣度、TX 與 Regime，下一完整 TX 日盤 open-to-close 並收盤歸零。FinMind 歷史資料
可能包含後續修訂，精確每日定稿時間為 `UNKNOWN`，所以此 Engine 只供探索，不支援 Signal、
Paper、Risk、Broker、Automation、部署或 Live。

`tx-taiwan-foreign-trust-agreement-breadth-intraday` 只接受事前凍結的外資與投信共識廣度假說。
`tx-taiwan-foreign-trust-agreement-close-value-intraday` 只接受事前凍結的外資與投信同方向收盤價換算淨額假說。
同一四碼股票必須同時具備 `Foreign_Investor` 與 `Investment_Trust`；兩者淨額同為正或同為負才
進入方向分母，分歧、缺值或零淨額固定排除。只允許 Bull-long／Bear-short，使用已完成日資料，
下一完整 TX 日盤 open-to-close 並收盤歸零。此 Engine 只供探索，不支援 Signal、Paper、Risk、
Broker、Automation、部署或 Live。

## Research Hypothesis Run 契約

`run --hypothesis-file` 讓探索性研究直接綁定一份凍結假說，不必先在 Strategy Library 建立假的正式策略版本。

- `--strategy` 與 `--hypothesis-file` 必須二選一；研究假說的版本寫在檔內，不得另傳 `--version`。
- 假說必須是 schema 1、`status: frozen`、`mode: research`，且 Signal、Paper、Risk、Broker、Live effect 全部為 `none`；任一不符即停止。
- Artifact 保留 `research_hypothesis` 類型及假說、Config、資料集合、Engine 版本與 Engine 原始碼的 SHA-256 輸入指紋；不註冊或改變正式 Strategy 狀態。
- Coverage 未達正式門檻時，只有 Engine 已支援確定性績效、凍結 Hypothesis 與 Coverage Evidence 完全綁定、資料完整且 Config 保持 final holdout 封存，才可依 `rules/research-sample-recency.md` 執行一次探索損益。Artifact 必須標記 `exploratory_performance_screen_only`，不得用於 Strategy 登錄、Validation、Qualification、Paper 或 Live。
- 這不是 Release、Qualification 或交易例外路徑；若研究結果存活，仍須另行建立正式策略並完成目標 Runtime 的驗證。
- `--minute-source` 預設 `shioaji`（Market CLI 的 immutable Shioaji `FuturesKbars1m`）。`finmind-tick` 改讀 Market CLI 的
  `FuturesKbars1mFromTick`（FinMind 逐筆衍生；日盤讀 `<product>/`、夜盤讀 `night/<product>/`），只接受 `--hypothesis-file`；Artifact 寫入
  `minute_market_source` 與 `minute_market_evidence_ceiling=exploratory_only`，evidence 類型為
  `finmind_tick_minute_kbars_manifest` 且 `qualification_eligible=false`。兩個來源不混用、不互補；
  Strategy Library 的 `--strategy` 執行與 Risk CLI 的 Paper 候選評估只認 Shioaji 來源。

## 自主研究 Regime 覆蓋率預檢

`coverage` 是正式 Candidate 登錄前的確定性研究 Gate。它只讀取 Candidate 草稿、固定日盤
Config、版本化 Regime／Product Spec 與 Market Tool 已驗證資料，計算評估區間中可分類、符合
事前 `regime_eligibility` 且具備策略實際執行資料的觀察數。

`tx-taifex-closing-bid-ask-spread-bear-continuation-intraday` 是 coverage-only Engine。它只使用官方
TAIFEX 日盤最後最佳買賣價，且只保留與當日 FinMind TX 成交量最大單一月契約相同的完整雙邊報價；以
前 252 筆、最少 126 筆相同口徑觀察的 nearest-rank 第 80 百分位判定價差高檔。只有前一完成日 Bear、
下一日同契約、到期安全且完整 open/close 的日子計作空方事件；它不讀報酬、不算 PnL、不產生 Signal，
也不支援 Paper 或 Live。

`tx-taifex-closing-bid-ask-spread-sideway-reversal-intraday` 同樣只做 Coverage：只限先前完成日為
Sideway Low／Normal、收盤價差達 prior-only 第 80 百分位且當日 TX open-to-close 非零。當日下跌只計
隔日多方候選、當日上漲只計隔日空方候選；同樣要求同契約、到期安全與下一完整日盤，並且不讀報酬、
不算 PnL、不產生 Signal、Paper 或 Live 權限。

- 2026-08-22 之後建立的新研究週期，Config 評估區間與 Coverage 用途必須符合
  `rules/research-sample-recency.md` 事前固定的舊資料壓力、近期 OOS 與最後未看樣本分工；CLI
  只計數，不替 Agent 選擇或改寫窗口。
- 只接受未登錄的 Schema v5 `idea` 草稿，且 `research_coverage.minimum_eligible_regime_observations` 必須至少為 12。
- `tx-day-price-shock-night-reversal` 另要求日盤訊號與同交易日夜盤使用同一明確 near 契約、
  日盤 OHLC 與夜盤 open／close 完整、到期距離安全，且夜盤收盤後歸零；不符合的日期不計入
  `session_intersection_observations` 或合格 Regime 樣本。
- `tx-day-price-shock-cross-session-reversal` 仍拒絕並回傳
  `research_coverage_session_intersection_unsupported`；日盤 Regime 計數不能充當跨 Session
  執行 Evidence。
- `tx-taiwan-total-turnover-participation-intraday` 是 coverage-only Engine。它使用既有封存現貨資料的
  `total_turnover_money_twd`，以排除當日的前 252 筆、最少 126 筆參考資料計算第 70 百分位，
  並只計入 Bull 上漲多方或 Bear 下跌空方、下一完整日仍是同一明確契約且到期安全的事件。
  Artifact 分開記錄多方與空方事件數；此 Engine 不支援 `run`、`signal` 或任何績效與交易效果。
- `tx-taiwan-total-turnover-participation-bull-continuation-intraday` 是獨立的 Bull-only Research
  Hypothesis Engine。它同樣使用 `total_turnover_money_twd` 與排除訊號日的 252／126 筆 prior-only
  第 70 百分位，但只接受前一完成日 Bull Low／Normal／High、訊號日 TX 嚴格上漲的多方事件。
  `coverage` 分別檢查近期兩段窗口與 120 筆總事件門檻，不計算績效；通過後才可用凍結的
  `run --hypothesis-file` 計算 6／8 點單邊成本情境。進場固定為下一完整 TX 日盤同一明確契約 open，
  close 歸零；換約、超過四日曆日、到期不安全、缺價、Bear／Sideway／uncertain 全部持有現金。
  此 Engine 不支援 `signal`、Paper、Risk、Broker、Automation、部署或 Live。
- `tx-taiwan-down-turnover-dominance-sideway-continuation-intraday` 是 coverage-only Engine。它只在
  前一完整日的四碼證券下跌成交金額占方向成交額嚴格大於 50%，且 prior-completed Regime 為
  Sideway Low／Normal 時，計入下一完整 TX 日盤空方事件；等於 50%、資料缺漏、其他 Regime、
  換約、超過四個日曆日或到期少於三個交易日都保持現金。Artifact 分列 2019–2022 與
  2023–2025 兩段近期窗口，只計事件，不計 PnL、勝率、Sharpe 或 Signal；不支援 `run`、Paper 或 Live。
- `tx-bear-friday-de-risking-intraday` 先以 `coverage` 計算 Bear 星期五事件。只有 Asia/Taipei
  ISO 星期五、前一完成 Regime 為 Bear Low／Normal／High、當日明確 near 契約 open／close 完整、
  與前一 Regime 日相隔不超過四個日曆日且到期至少三個交易日時，才計為同日日盤空方事件。
  星期五休市不前移星期四，其他星期、其他 Regime、缺價或到期不安全都保持現金。Coverage 分列
  old_stress 與兩段近期窗口，不讀取當日損益，也不產生 Signal 或交易效果。原版結果為總數112、
  舊段65、2019–2022為38、2023–2025為9，只有最新窗口未達20；因此只能透過 rejected-strategy
  reassessment 的 frozen wrapper，以 `run --hypothesis-file` 計算原本事前固定的6／8點單邊成本。
  Run 必須重現原112筆並精確綁定原 Hypothesis、Candidate、Coverage Config 與 Artifact，固定標記
  `exploratory_performance_screen_only`，不改舊 Reject，也不支援 Strategy Qualification、Signal、Paper、
  Risk、Broker、Automation、Deployment或Live。
- `tx-regime-opening-countermove-failure-intraday` 是 coverage-only Research Engine，分開檢查 Bull-long
  與 Bear-short。它只使用完整 300 根的 TXFR1 日盤：Bull 必須是前一完成日 Bull、09:00 close 嚴格低於
  08:46 open，且 09:15 close 嚴格重新高於同一 open；Bear 為完全鏡像。等於邊界、缺少完整日、
  Sideway／uncertain 或方向不符都保持現金。每條 specialist 分別要求總事件 40、2020–2022 與
  2023–2025 各 15；Coverage 不讀 PnL、勝率或 Sharpe，並只載入 request end 不晚於 2025-08-19 的
  bounded daily/minute snapshots。原 Bull 結果為總數48、兩段5與43，只有早期窗口不足；因此
  rejected-strategy reassessment 的 frozen Bull wrapper 可用 `run --hypothesis-file` 計算原本固定的6／8點
  單邊成本。Run 必須精確重現48筆並綁定原 Hypothesis、Candidate、Coverage Config 與 Artifact，固定
  標記 `exploratory_performance_screen_only`。Bear仍未開放；兩者都不支援Signal、Paper、Risk、Broker或Live。
- `tx-regime-opening-vwap-acceptance-intraday` 是 Research-only Engine，先分開檢查 Bull-long
  與 Bear-short。它只使用完整 300 根的 TXFR1 日盤，並以 08:46–09:15 的 30 根 bar 計算
  `sum(((high+low+close)/3)*volume)/sum(volume)`；總成交量必須為正且所有輸入必須有限。
  Bull 必須是前一完成日 Bull 且 09:15 close 嚴格高於 VWAP；Bear 為前一完成日 Bear 且 close
  嚴格低於 VWAP。相等、零成交量、缺 bar、其他 Regime 或方向不符都保持現金。每條 specialist
  分別要求總事件 100、2020–2022 與 2023–2025 各 30；Coverage 不讀績效或產生 Signal，且只載入
  request end 不晚於 2025-08-19 的 bounded daily/minute snapshots。通過 Coverage 的 frozen Bull
  hypothesis 可用 `run --hypothesis-file` 進行正式研究回測；Coverage 為97筆、只差正式門檻3筆的
  frozen Bear hypothesis 可依新版研究分流執行一次探索損益。兩者都必須精確綁定 Candidate、Coverage
  Config 與 Coverage Artifact；進場固定為同日 09:16 bar open，13:45 bar close 歸零，無 stop／target。
  Bear Run 固定標記 `exploratory_performance_screen_only`，不改原 Reject，也不能進 Validation、Paper 或
  Live。此 Engine 不支援 Signal、Paper、Risk、Broker、Automation 或 Live。
- `txo-oi-strike-magnet-sideway-reversion-intraday` 是 Research-only Engine。它使用 FinMind
  `TaiwanOptionDaily` 的最近月月契約日盤鏈，只看距第三個星期三5–20日、至少10個同時具有Call與Put
  的履約價。每個履約價固定以 `Call OI + Put OI` 計算，唯一最大值才是 magnet strike；最高值並列、
  資料不完整或 magnet 距同月份TX參考價不足0.5%時一律cash。只有前一完成Regime為Sideway Low／
  Normal時，magnet在TX上方計下一完整日盤多方、在下方計空方，方向固定朝magnet。Coverage只核對
  總數120、多空各30、2019–2022與2023–2025各40，不計PnL、勝率、Sharpe、Stop成交或Signal，
  並禁止讀取2025-08-20之後資料。通過後只有完全相同的凍結Hypothesis、Candidate、Coverage與Config
  可用`run --hypothesis-file`執行6／8點單邊成本與380點保護停損；仍不支援Signal、Paper、Risk、
  Broker或Live。
- `txo-oi-center-migration-regime-continuation-intraday` 是 Coverage-only Research Engine。它與靜態
  magnet 共用同一個 Call／Put 配對履約價深模組，但不找最大履約價、不計價格距離，也不做 Sideway
  磁吸。每個最近月5–20日月契約至少需要10個同時具有Call與Put OI的履約價，以
  `sum(strike*(Call OI+Put OI))/sum(Call OI+Put OI)`計算整體重心；只比較四個日曆日內、同一契約的
  相鄰完整觀察，重心移動除以當日同月份TX結算價後絕對值至少0.25%。重心上移且Regime為Bull才計
  多方，重心下移且Regime為Bear才計空方；Sideway、方向相反、換月、到期不安全或隔日缺價皆cash。
  Coverage固定要求總數100、多空各30、2019–2022與2023–2025各40，不計return、PnL、勝率、
  Sharpe、最佳交易或Signal，並禁止讀取2025-08-20之後資料。原版結果為總數97、多方66、空方31、
  兩段近期57與40，只有總數不足；因此只能透過 `research-20260831-rejected-strategy-reassessment` 的
  frozen wrapper，以 `run --hypothesis-file` 執行原本事前固定的6／8點單邊成本、380點停損與同日收盤
  歸零。Run 必須精確綁定原 Hypothesis、Candidate、Coverage Config 與97筆 Coverage Artifact，並固定
  標記 `exploratory_performance_screen_only`。它不改舊 Reject，也不支援 Strategy Qualification、Signal、
  Paper、Risk、Broker、Automation、Deployment或Live。
- `tx-bull-opening-vwap-oi-center-downward-veto-intraday` 是 Coverage-only interaction Engine。它先
  使用前一完成日 Bull Regime 與執行日 08:46–09:15 HLC3 成交量 VWAP，找出 09:15 close 嚴格站上
  VWAP 的原始多方機會；再使用前一完成日、同一月契約的 Call＋Put OI 加權重心移動作為 veto。
  重心移動小於等於 `-0.25%` 時只取消多單，其他有效移動保留原多單；OI 不得建立空單、反轉、加碼
  或改變信心。缺少完整 OI 鏈、同契約移動、日期交集、到期安全或前日資料時必須 cash。Coverage
  固定要求保留多單至少100筆、2020–2022與2023–2025各30筆，且至少20筆原始多單被 veto；它只
  回報保留、取消與資料缺漏計數，不計 return、PnL、勝率、Sharpe 或 Signal，並禁止讀取
  2025-08-20之後資料。此 Engine 不支援 `run`、Strategy Qualification、Paper、Risk、Broker、
  Automation、Deployment 或 Live。
- `tx-bull-opening-vwap-excessive-positive-gap-veto-intraday` 是 Coverage-only interaction Engine。
  它沿用同一個 Bull 早盤 VWAP Interface，但只以完成的08:46 bar open與前一完整日同一明確front
  契約close計算signed gap；契約改變、日曆間隔超過四日或價格缺漏都cash。門檻只使用當天以前最多
  252筆、至少126筆有效絕對gap，採既有linear interpolation第80百分位；signed gap嚴格大於門檻
  時只取消多單，負gap、零gap及非過度正gap保留原多單。Coverage固定要求保留多單至少100筆、
  2020–2022與2023–2025各30筆，且至少20筆被veto；不計return、PnL、勝率、Sharpe或Signal，
  並禁止讀取2025-08-20之後資料。此Engine不支援`run`、Strategy Qualification、Paper、Risk、
  Broker、Automation、Deployment或Live。
- `txo-atm-implied-move-bear-continuation-intraday` 是 coverage-only Research Engine。它使用 FinMind
  `TaiwanOptionDaily` 的月契約日盤資料，選距第三個星期三 15–45 日、與同月份 TX 參考價最接近且
  誤差不超過 0.005 的同履約價 ATM Call／Put；兩腿須有正結算價與至少一口未平倉。固定指標為
  `(Call結算價 + Put結算價) / TX參考價`，門檻只用當日前最多252筆、至少126筆完整觀察的第80百分位。
  只有前一完成 Regime 為 Bear Low／Normal／High、指標嚴格高於 prior-only 門檻且 TX 訊號日收跌，
  才計下一完整同契約、到期安全 TX 日盤空方事件。Coverage 只核對總數與空方各100、2019–2022與
  2023–2025各40，不計 PnL、勝率、Sharpe、Stop成交或 Signal，並禁止讀取2025-08-20之後資料。
  例外只有一種：Coverage Config 的 `final_unseen_history` 精確等於
  `{start: 2025-08-20, end: 2026-10-28, access: opened_by_decision, decision: workspace/plans/2026-10-30-research-batch-2.md}`
  時，才把封印邊界改到 2026-10-28（研究批次 2 的重算）；其他任何描述子都維持 2025-08-19。
  通過前不支援 `run`、Paper、Risk、Broker 或 Live。
- `txo-downside-skew-bear-continuation-intraday` 是 coverage-only Research Engine。它只使用 FinMind
  `TaiwanOptionDaily` 的 TXO 日盤結算價：每個完整觀察日選第三個星期三到期尚有 15–45 日的最近月契約，
  以同月份 TX 正結算價（缺少時才用正收盤價）選最接近 0.95 的 put 與 1.05 的 call，履約價比例誤差
  最多 0.005，且兩邊未平倉量至少 1。只有 `ln(put/call)` 相較五個完整選擇權觀察前嚴格上升、TX
  訊號日收跌，且前一完成 Regime 為 Bear Low／Normal／High，才計入下一完整 TX 日盤空方事件。
  下一日必須維持同一明確 TX 契約、open／close 完整、間隔不超過四日且到期安全；否則持有現金。
  Coverage 只核對總數與空方各 100、2019–2022 與 2023–2025 各 40，不計 PnL、勝率、Sharpe 或 Signal，
  並禁止讀取 2025-08-20 之後的封存資料（同上，只有批次 2 的 `opened_by_decision` 描述子能把邊界
  改到 2026-10-28）。資料由 Market CLI 寫入本機研究 DuckDB，Backtest 只透過
  `load_txo_option_daily` 的唯讀邊界讀取指定日期；缺少批次、雜湊不一致或封存範圍外資料一律 fail-closed。
  通過以前不支援 `run`、Paper、Risk、Broker 或 Live。
- `tx-taiwan-market-cap-leadership-bull-continuation-intraday` 先以 `coverage` 檢查 Bull 權值領導事件。
  前一完整日的四碼證券市值加權日內報酬必須嚴格大於零且嚴格高於橫截面中位數，prior-completed
  Regime 必須是 Bull Low／Normal／High；不使用 TX 訊號日方向。下一完整日必須維持同一明確契約、
  日曆間隔不超過四日、open／close 完整且到期至少三個交易日。Coverage 只計多方事件與兩段近期
  窗口，不計 PnL、勝率、Sharpe 或 Signal；通過後可用凍結的 `run --hypothesis-file` 計算同規則下
  下一完整日 open-to-close 做多的 6／8 點單邊成本情境，仍不支援 Signal、Paper 或 Live。
- `tx-prior-day-failed-breakout-sideway-reversal-intraday` 是 coverage-only Research Engine。它只看
  TX 本身的同契約完整日盤：前一完成日 Regime 必須為 Sideway Low／Normal；訊號日若高點嚴格突破
  前高後收回前高以下，只計一筆隔日空方事件；若低點嚴格跌破前低後收回前低以上，只計一筆隔日
  多方事件。上下兩邊同時發生、只碰到邊界、換約、缺價、超過四日曆日或到期不安全都不計。
  `coverage` 只核對總數 120、多空各 30，以及 `recent_oos_1`／`recent_oos_2` 各 40 的事前門檻，
  不讀取隔日盈虧、不算勝率或績效。通過以前不支援 `run`、`signal` 或任何交易效果。
- `tx-prior-day-range-contraction-sideway-reversal-intraday` 是 Research-only Engine。它要求
  前一完成 Regime 為 Sideway Low／Normal，訊號日與前一日、下一執行日皆維持同一明確 TX 契約，
  且訊號日 high-low 嚴格小於前一日 high-low。訊號日上漲只計隔日空方事件，下跌只計隔日多方
  事件；等幅、擴張或十字線維持現金。`coverage` 只核對總數 120、多空各 30，以及兩段近期各 40，
  不讀取隔日 PnL。通過後才可用凍結的 `run --hypothesis-file` 計算下一完整日盤同契約
  open-to-close 在 6／8 點單邊成本下的結果；永遠不支援 `signal`、Paper、Risk、Broker 或 Live。
- `tx-taiwan-foreign-trust-disagreement-sideway-reversal-intraday` 先以 `coverage` 檢查事件數。它只接受
  Market CLI 封存的外資／投信每日同向與分歧家數；分歧家數嚴格大於同向家數、前一完成 Regime 為
  Sideway 且訊號日 TX 有漲跌時，才計入下一完整日盤反向事件。下一日必須維持同一明確契約且到期安全。
  Coverage Artifact 分開記錄多方、空方與兩段近期窗口事件數，不計算 PnL、勝率或 Sharpe。通過後，
  已登錄的同一凍結 Strategy 可用 `run` 計算次日日盤 open-to-close 的成本後績效；仍不支援 `signal`、
  Paper、Risk、Broker 或 Live。
- `tx-taiwan-day-trading-breadth-overheat-reversal-intraday` 的 `coverage` 使用四碼證券
  當沖參與家數除以同日正成交家數，以排除當日的前 252 筆、最少 126 筆參考資料計算第 80 百分位；
  只計入 Bull 上漲後隔日做空或 Bear 下跌後隔日做多，且下一完整日必須仍是同一明確契約並保持到期
  安全。Artifact 分開記錄 Bull-short 與 Bear-long 次數；通過 Coverage 後可用凍結 Research Hypothesis
  執行 `run`，但仍不支援 `signal` 或任何交易效果。
- `tx-taiwan-gap-rejection-breadth-intraday` 的 `coverage` 把兩個事前固定方向分開計數：Bull
  專家只看至少 50 檔顯著向下跳空時的收回比例並做多，Bear 專家只看至少 50 檔顯著向上
  跳空時的跌回比例並做空。門檻只使用當日前最近 252 筆合格觀察、至少 126 筆，取第 80
  百分位；下一完整日必須仍是同一明確契約且到期安全。通過 Coverage 後可用各自的凍結
  Research Hypothesis 執行 `run`，但仍不支援 `signal` 或任何交易效果。
- `tx-taiwan-weak-close-breadth-bear-continuation-intraday` 是 coverage-only Engine。它使用四碼證券
  收盤位於各自日內高低區間底部 20% 的家數比例，以排除當日的前 252 筆、最少 126 筆參考資料
  計算第 80 百分位；只計入前一完成 Regime 為 Bear、訊號日 TX 收跌、下一完整日仍是同一明確
  契約且到期安全的空方事件。Artifact 同時計算 2018–2021 與 2022–2025 兩個事前窗口；第二個窗口
  只接受原本的 2025-08-19 或研究批次 2 的 2026-10-28 結束日，其他日期一律拒絕。目前不支援
  `run`、`signal`、績效或交易效果。
- `tx-taiwan-cross-sectional-coherence-continuation-intraday` 是 coverage-only Engine。它使用四碼證券
  開盤到收盤報酬的中位數絕對偏差，以排除當日的前 252 筆、最少 126 筆參考資料計算第 30 百分位；
  只計入 Bull 上漲後隔日做多或 Bear 下跌後隔日做空，且下一完整日必須仍是同一明確契約並保持到期
  安全。Artifact 分開記錄 Bull-long 與 Bear-short 次數；此 Engine 不支援 `run`、`signal`、績效或
  交易效果。
- `tx-taiwan-cross-sectional-dispersion-bear-reversal-intraday` 是 coverage-only Engine。它使用同一個
  四碼證券日內報酬中位數絕對偏差，以排除當日的前 252 筆、最少 126 筆參考資料計算第 70 百分位；
  只計入前一完成 Regime 為 Bear、訊號日 TX 收跌、下一完整日仍是同一明確契約且到期安全的隔日做多
  事件。FinMind 缺少的週末補班觀察明確視為現金，缺少平日觀察則拒絕 Coverage；近期檢查另要求
  2019–2022 與 2023–2025 兩段各自達到凍結事件數。此 Engine 不支援 `run`、`signal`、績效或交易效果。
- `tx-twse-sector-relative-strength-sideway-reversal-intraday` 是 coverage-only Engine。它使用 TWSE 官方
  電子類與金融保險類報酬指數的單日報酬差，以排除當日的前 252 筆相對報酬計算第 20／80 百分位；
  只在前一完成 Regime 為 Sideway Low／Normal 時，把電子相對極弱計為下一日多方、相對極強計為下一日
  空方。下一完整日必須維持同一明確 TX 契約且到期安全。Artifact 分開記錄多方、空方與兩段 AI 時代
  窗口事件數，且每個窗口可事前固定不同的最低事件門檻；不計算 PnL、勝率或 Sharpe，也不支援
  一般`signal`、Paper或Live。原結果61筆、兩段27與34，僅第一段少3筆；reassessment wrapper可精確
  綁定原Coverage，以`run --hypothesis-file`執行固定6／8點成本。Owner另可用一次性、事前固定標準的
  final-holdout config開啟2025-08-20至2026-08-19；兩種結果都只供研究，不直接授予資格。
  `tmf-twse-sector-relative-strength-sideway-reversal-intraday` 是獨立TMF移植版本：訊號仍使用相同官方
  類股資料與前一完成TX Regime，執行改為同契約TMF隔日open、380點保護停損或close，成本固定6／8
  點每邊。它只供本機淘汰與Development重跑；未完成Signal Runtime與Paper Release前不得進Paper。
- `tx-twse-sector-five-day-leadership-sideway-continuation-intraday` 是 research-only Engine。它使用同一份
  TWSE 官方電子類與金融保險類報酬指數，比較訊號日與前四個完整觀察所形成的五觀察累積報酬；電子
  嚴格領先計為下一日多方，金融嚴格領先計為下一日空方。只計前一完成 Regime 為 Sideway Low／Normal、
  下一完整日維持同一明確 TX 契約且到期安全的事件。Artifact 分開記錄多方、空方與 2021–2022、
  2023–2025 兩個固定窗口事件數。Coverage 通過後，`run --hypothesis-file` 可用相同規則計算 6／8 點
  成本後的本機探索績效；仍不支援 `signal`、Paper 或 Live。
- `tx-twse-limit-imbalance-regime-continuation-intraday` 是 coverage-only Engine。它只使用 TWSE 官方
  股票範圍的漲停與跌停家數，不使用一般漲跌家數、最低家數、比例或歷史分位。前一完成 Regime 為
  Sideway Low／Normal 時，漲停較多計為下一日多方、跌停較多計為下一日空方；Bear Low／Normal／High
  只在跌停較多時計為下一日空方。家數相同、Bull、資料缺漏、換約或到期不安全皆為現金。Artifact
  分列多空及 2021–2022、2023–2025 兩個固定窗口事件數，不計算 PnL、勝率或 Sharpe，也不支援
  `run`、`signal`、Paper 或 Live。
- `tx-taiex-tpex-relative-risk-appetite-bear-continuation-intraday` 是 coverage-only Engine。它只比較
  FinMind 成對的 TAIEX 與 TPEx 含息指數單日報酬，不使用分位數或尾端門檻。只有 TPEx 報酬低於
  TAIEX、同日 TX 收跌，且前一完成 Regime 為 Bear 時，才計為下一完整 TX 日盤的空方機會；下一日
  必須維持同一明確契約、具完整 open／close 且到期安全。Artifact 分列 2019–2022 與 2023–2025
  事前窗口事件數；不計算 PnL、勝率、Sharpe 或訊號，也不支援 `run`、Paper 或 Live。
- `tx-taiwan-government-bank-support-sideway-rebound-intraday` 是 coverage-only Engine。它使用
  FinMind `TaiwanStockGovernmentBankBuySell` 每日全部 Provider rows 的買賣金額合計；只有前一完整
  Regime 為 Sideway Low／Normal、TX 訊號日 open-to-close 下跌且公股行庫淨買超嚴格大於零時，
  才計算下一完整同契約 TX 日盤 open-to-close 多方事件。訊號日與下一交易日間隔最多四個日曆日，
  且兩日都必須通過到期安全。官方五個已知 Provider 缺漏日只視為現金；其他必要 TX 交易日缺漏
  直接拒絕。它不使用分位數或尾端門檻、不開啟 Final Holdout。原結果為61筆、兩段13與48，只有
  第一段不足；reassessment wrapper 可精確綁定原 Coverage，以 `run --hypothesis-file` 執行原本固定
  的6／8點單邊成本。結果只供探索，不支援Strategy Qualification、Signal、Paper、Risk、Broker或Live。
  Owner可另用一次性final-holdout config開啟2025-08-20至2026-08-19；未達事前事件門檻即停止。
- `tx-taiwan-market-cap-narrow-leadership-sideway-reversal-intraday` 是 coverage-only Engine。它只在
  同日四碼證券的市值加權 open-to-close 報酬嚴格大於零、橫截面報酬中位數嚴格小於零、TX 同日
  也收漲，且前一完成 Regime 為 Sideway Low／Normal 時，計入下一完整 TX 日盤的空方事件。
  訊號日與下一交易日最多相隔四個日曆日，必須維持同一明確契約、open／close 完整且到期安全。
  它不使用分位數或事後調整的極端門檻；Artifact 分列 2019–2022 與 2023–2025 兩段近期事件數，
  不計算 PnL、勝率、Sharpe 或訊號，也不支援 `run`、Paper 或 Live。
- `tx-taiwan-market-cap-relative-breadth-bear-continuation-intraday` 是 coverage-only Engine。它不限制
  兩個現貨報酬的絕對正負，只要求市值加權四碼證券報酬嚴格高於四碼證券報酬中位數、TX 同日收跌，
  且前一完整 Regime 為 Bear Low／Normal／High，才計入下一完整 TX 日盤空方事件。相等時現金；
  下一日必須維持同一明確契約、open／close 完整且到期安全。Artifact 分列 2019–2022 與
  2023–2025 兩段事件數；不使用分位數，不計算 PnL、勝率、Sharpe 或訊號，也不支援 `run`、Paper 或 Live。
- `tx-taiwan-market-cap-relative-breadth-sideway-breakdown-intraday` 是 coverage-only Engine。它同樣只比較
  市值加權四碼證券報酬與四碼證券報酬中位數，但限定前一完整 Regime 為 Sideway Low／Normal，並要求
  TX 訊號日收跌，才計入下一完整 TX 日盤空方事件。這是在盤整中尋找支撐失效警告，不使用隔日才知道的
  Regime 標籤、分位數或絕對現貨報酬正負；不計算 PnL、勝率、Sharpe 或訊號，也不支援 `run`、Paper 或 Live。
- `tx-taiwan-cross-sectional-median-two-day-sideway-breakdown-intraday` 是 coverage-only Engine。它不比較市值，
  只要求四碼證券橫截面日內報酬中位數連續兩個交易日嚴格低於零、第二日 TX 收跌，且前一完整 Regime 為
  Sideway Low／Normal，才計入下一完整 TX 日盤空方事件。第一日 TX 不限制方向；訊號日與執行日必須維持
  同一明確契約、價格完整且到期安全。它不計算 PnL、勝率、Sharpe 或訊號，也不支援 `run`、Paper 或 Live。
- Artifact 只能寫入 `workspace/research/cycles/`，不可覆寫；重試只有內容完全相同時可冪等重用。
- 結果只有 `coverage_sufficient` 或 `coverage_insufficient`。不足是正常研究停止，不是策略績效失敗。
- `coverage_sufficient` 只允許草稿補上雜湊綁定 Evidence 後交給 `strategy register`；它不代表有 Edge、不等於交易筆數、不替代 Round Trip、成本、Validation、Paper 或 Live Gate。
- 此命令不執行 Backtest、不計算報酬／Sharpe、不產生 Signal、不註冊策略、不建立 Portfolio、Risk、Broker 或任何委託效果。

## Engine Fingerprint契約

`fingerprint`只讀取Repository內目前Backtest實作及Golden Tests，以Engine為單位產生確定性行為指紋；不讀市場資料、不執行策略、不產生績效，也不改變生命週期。

- 目前支援`tx-directional-carry`、`tx-sideway-confirmed-reversion`、`tx-day-price-shock-night-reversal`與`tx-day-price-shock-cross-session-reversal`。
- 每個Engine明確列出會影響其資料處理、Regime、狀態轉移、成本、損益、到期安全及Signal的實作元件。
- 每個Engine明確列出相關Golden Test方法；Fingerprint包含各元件及相關測試的獨立SHA-256。
- 最終`fingerprint`只由Schema、Engine ID、行為版本、Engine契約、相關實作元件及相關Golden Tests的正規化內容計算。
- 整個`backtest.py`、整個測試檔、其他Engine、新增無關命令或無關Golden Tests的雜湊只能作Evidence揭露，不得進入Engine Fingerprint。
- 任一已登錄元件或Golden Test不存在時fail-closed，不得略過。
- Fingerprint相同只證明登錄的Engine行為表面未改變；前瞻Protocol仍須另外綁定Strategy、Config、Regime、Product Spec與資料截止點。
- Fingerprint不同時不得把新Runtime當成相容；必須完成事前資料重現性比較，並由新版Protocol決定延續或重設前瞻起點。
- Tool不替Validation Agent判斷策略合格，也不建立Portfolio、Risk、Broker、Paper或Live效果。

目前支援：

- `tx-trend-following`：雙均線基準與 Regime-aware 版本。
- `tx-bull-pullback-recovery`：研究專用；只在 Bull 慢速多頭中，等待回檔後跨日確認止跌，再持有明確契約至均線、停損、狀態失效、換約、到期安全或最長持有日數退出。
- `tx-sideway-mean-reversion`：僅在 `Sideway × Low/Normal` 的有狀態雙向均值回歸。
- `tx-sideway-confirmed-reversion`：先確認 Regime 持續，再由 armed state 等待價格反轉後進場。
- `tx-high-volatility-breakout`：僅在 `Bull × High` 做多、`Bear × High` 做空的 Donchian／ATR 有狀態突破。
- `tx-term-structure-carry`：近月／次近月 Calendar Spread 的期限結構極值收斂狀態機。
- `tx-directional-carry`：以相鄰月份期限結構決定明確近月單一期貨方向的持有策略。
- `tx-prior-day-carry-intraday`：以前一完整日盤訊號決定次日日盤開盤至收盤的明確契約日內部位。
- `tx-prior-day-price-shock-intraday-reversal`：以前一完整日盤明確 near 契約的價格衝擊與真實波幅，決定次日日盤反向 open-to-close 部位。
- `tx-prior-day-session-feature-intraday`：研究專用；從前一完整日盤的報酬、收盤位置或成交量確認報酬擇一，依事先固定的順勢／反轉方向決定次日日盤 open-to-close 部位。
- `tx-prior-day-minute-structure-intraday`：研究專用；只讀取 Market CLI 驗證的完整 `TXFR1` 分鐘日，執行事先凍結的尾盤量價或開盤失敗結構，次日日盤 open-to-close 並強制收盤歸零。
- `tx-same-day-opening-intraday`：只接受凍結 Research Hypothesis；使用已完成的同日開盤觀察窗，下一分鐘 open 才能進場，依凍結的時間／停損／停利退出，並強制日盤收盤前歸零。
- `tx-daily-event-multiday`：研究專用；只接受凍結 Research Hypothesis，沒有 Regime Gate。以交易日曆事件（`turn_of_month`、`pre_holiday`）、前一交易日的期交所 TXO 未平倉 P/C 比分位（`put_call_oi_ratio_extreme`）、前一交易日已完成夜盤的量能（`night_volume_burst`）、前一交易日的期現價差偏離（`basis_deviation`）或前一交易日的 TXO 買賣權隱含波動差（`option_iv_spread`）決定方向，在執行日日盤 open 進場、持有固定交易日數、最後一日日盤 close 歸零；380 點類保護停損以日線 high／low 判定、跳空以 open 成交；視窗內換約或距到期不足即不進場。
- `tx-large-trader-open-interest-intraday`：研究專用；以前一完成報告日的期貨／選擇權大額交易人未沖銷部位，選擇性搭配已完成夜盤反應，決定次日日盤 open-to-close 部位並強制收盤歸零。
- `tx-market-open-interest-intraday`：研究專用；以前一完整日盤的價格與同契約全市場未平倉量變化，選擇性搭配已完成夜盤反應，決定次日日盤 open-to-close 部位並強制收盤歸零。
- `tx-market-wide-options-sentiment-intraday`：研究專用；只執行兩條凍結的市場整體 TXO Put/Call prior-only 規則，固定次日日盤 open-to-close、12 點成本與收盤歸零。
- `tx-twse-market-breadth-intraday`：研究專用；只執行兩條凍結的上市股票漲跌家數 prior-only 規則，固定次日日盤 open-to-close、12 點成本與收盤歸零。
- `tx-taiwan-four-digit-breadth-intraday`：研究專用；只執行兩條凍結的全台四碼混合市場 Regime 專用規則，不提供門檻、方向、universe 或 Regime 搜尋。
- `tx-taiwan-foreign-buy-breadth-intraday`：研究專用；只執行一條凍結的全台四碼外資買賣家數 Regime 順勢規則，不提供門檻、方向、投資人身分、universe 或 Regime 搜尋。
- `tx-taiwan-foreign-trust-agreement-breadth-intraday`：研究專用；只執行一條凍結的外資與投信同向家數 Regime 順勢規則，不提供門檻、方向、身分、universe 或 Regime 搜尋。
- `tx-taiwan-foreign-trust-disagreement-sideway-reversal-intraday`：研究專用；只執行已登錄的固定 Sideway 法人分歧隔日反轉規則，不提供門檻、方向、身分、universe 或 Regime 搜尋。
- `tx-taiwan-foreign-trust-agreement-close-value-intraday`：研究專用；只執行一條凍結的外資與投信同方向淨股數乘同日收盤價的 Regime 順勢規則；換算值不是實際成交金額，不提供門檻、方向、身分、價格、universe 或 Regime 搜尋。
- `tx-dealer-hedging-pressure-intraday`：研究專用；只執行凍結的自營商 TX／TXO 相反避險流量與 Bull／Bear 隔日解除規則，不提供門檻、方向、身分、公式或 Regime 搜尋。
- `tx-day-price-shock-night-reversal`：以同交易日完整日盤明確 near 契約的價格衝擊與真實波幅，決定15:00至次日05:00夜盤反向 open-to-close 部位，05:00後強制為現金。
- `tx-day-price-shock-cross-session-reversal`：以完整日盤價格衝擊決定同日夜盤反向部位，跨越05:00至08:45閉市區間並最晚於下一完整日盤13:45歸零；週末與長假不進場。

`signal` 支援 `tx-directional-carry`、`tx-prior-day-carry-intraday`、`tx-prior-day-price-shock-intraday-reversal`、`tx-day-price-shock-night-reversal`、`tx-day-price-shock-cross-session-reversal`與`tx-foreign-positioning-global-intraday` Engine（含 Schema v4／v5 明確引用這些 Engine 的 Strategy ID）。它使用截至 `as-of` 的不可變 Market Artifact 重建策略狀態，輸出已凍結執行Session的 `long`／`short`／`flat` 原始訊號，不計算或讀取未來報酬，不做 Portfolio 決策，也不產生委託。

`tx-prior-day-session-feature-intraday`、`tx-prior-day-minute-structure-intraday`、`tx-same-day-opening-intraday`、`tx-large-trader-open-interest-intraday`、`tx-market-open-interest-intraday`、`tx-market-wide-options-sentiment-intraday`、`tx-twse-market-breadth-intraday`、`tx-twse-sector-relative-strength-sideway-reversal-intraday`、`tx-taiex-tpex-relative-risk-appetite-bear-continuation-intraday`、`tx-taiwan-four-digit-breadth-intraday`、`tx-taiwan-foreign-buy-breadth-intraday`、`tx-taiwan-foreign-trust-agreement-breadth-intraday`、`tx-taiwan-foreign-trust-disagreement-sideway-reversal-intraday`、`tx-taiwan-foreign-trust-agreement-close-value-intraday` 與 `tx-dealer-hedging-pressure-intraday` 明確不在 `signal` 支援清單；它們只能產生歷史探索證據。若某一固定規則通過研究，必須另行移植到 Go Runtime 並完成相同輸入輸出的 parity test，才能進入 Paper。

`signal`預設要求`as-of`位於凍結Config的`start_date`與`end_date`內。`--allow-prospective-as-of`只允許把`as-of`延伸至`end_date`之後的新完整市場資料，不允許早於`start_date`，也不修改Config、參數、歷史評估期間或既有證據。輸出必須保存Config期間、`as-of`、市場資料截止日、是否請求及是否實際使用前瞻延伸。此旗標本身沒有Portfolio、Risk、Execution、Paper或Live權限；營運流程只應由Strategy CLI在通過對應purpose生命週期閘門後使用。

`--session-evidence`目前只允許`tx-day-price-shock-night-reversal`搭配
`--allow-prospective-as-of`使用。Artifact必須位於受治理目錄，來源為永豐正式行情唯讀登入，
近月與次近月月份相鄰；上游 bar 起始或 bar 結束 timestamp 必須唯一還原為08:45至13:44
的 canonical 起始時間。近月接受完整300根，或邊界仍存在且只缺一個盤中未成交分鐘的299根；
次月只使用同範圍、相同正規化且唯一遞增的實際成交K棒，每層雜湊與OHLCV彙總必須一致。
這份資料只補足當日營運Signal，不改寫FinMind歷史，不可用於`run`、Research或
績效回測。輸出會明示`operational_session_evidence_used`並綁定Artifact SHA-256。
次月為稀疏成交K棒時，其成交量不得高於明確R1近月；相等時沿用既有順序選近月，
完整次月維持原`front_series`語義。

外資定位策略的 08:46 第一根 K 棒不是 `signal --session-evidence` 的輸入：Agent 在盤前先完成方向判斷，Go Runtime 再從 Paper manifest 的 `broker.entry_market` 取得已完成的一分鐘開盤觀察，套用 Signal 內的 `opening_gap_guard`。契約不同、觀察未完成、時間不是 08:46、資料過舊或跳空超標時都保持空手，Risk 與 Broker 不會收到新部位要求。歷史 `run` 則固定讀取 Market CLI 驗證的 immutable Shioaji TMFR1 分鐘 Snapshot：先依 Shioaji 官方結算日換月規則與已驗證歷史交易日解析 R1 當日交割月份，只有與策略選定月份相同時才可重播；月份不符或換月日無法唯一判定即保持現金。08:46 bar 的 open 只用於 gap guard，該 bar 完成後以 close 作為最早進場價，停損從 08:47 起依序重播，最晚以 13:45 close 歸零；缺少完整分鐘日亦保持現金。

Directional Carry Signal 另驗證年度版本化 TAIFEX 官方開休市日曆。未知年度、日曆缺失、持有契約缺價或證據不一致時 fail-closed；年度行事曆不能預知日後臨時休市，因此輸出會保留每日公告監控警告。

共同契約：

- 除下方明列的分鐘研究 Engine 外，歷史研究與`run`只讀取 Market Tool 已驗證的 FinMind `TaiwanFuturesDaily`不可變Snapshot；`tx-prior-day-minute-structure-intraday`、`tx-same-day-opening-intraday`與`tx-foreign-positioning-global-intraday`固定另讀 Market CLI 的 immutable Shioaji `FuturesKbars1m` Snapshot。
- 只使用日盤 `position` 與單一期貨契約，排除價差契約。
- 每日選擇成交量最大的單一期貨契約。
- 當日收盤形成訊號，套用至下一期收盤報酬。
- Candidate 指定 Regime Specification 時，以當日及以前資料標記歷史方向與波動狀態，並套用 Candidate 的適用／禁止規則。
- 歷史 Regime 標記是可重現的回測證據，不是 Market Agent 的每日最終判斷。
- 成本按部位變化的單邊點數扣除。
- 結果包含各 Regime 的觀察數、曝險、績效、現金比例及禁止狀態曝險。
- 績效為期貨點數與價格正規化報酬，不代表以特定保證金投入後的資金報酬。
- 結果保存於 `workspace/backtests/runs/<run_id>.json`。

`tx-trend-following` 額外契約（Engine 1.47.0 起，Regime 欄位相容性於 1.48.0 補齊，到期安全於 1.49.0 補齊）：

- Config 只能使用 Candidate 已凍結 `parameter_space` 內的 `fast_window`、`slow_window`、`max_holding_days` 與 `minimum_trading_days_to_expiry`，且必須符合 `slow_window > fast_window > 1` 與到期安全日數至少為 1。
- Schema v5 Candidate 與 Coverage 共用 canonical `allowed_positions`，而且每個適用 Regime 只能有一個方向；既有研究假說的單數 `allowed_position` 仍可讀取。若兩者同時存在但方向不同，必須停止，不得猜測。
- 快慢均線仍使用每日最大成交量契約的收盤序列形成訊號；實際持倉則綁定進場日的明確契約，損益只用該契約自己的收盤價，不得以新的主力月份替代。
- 持倉退出優先序固定為：主力契約改變、到期安全、Regime 不再適用、趨勢轉向或轉為空手、最長持有期間。
- 正式 Candidate 必須綁定版本化 Product Spec。Backtest CLI 依商品最後交易日與本次已驗證日盤交易日計算剩餘交易日；小於或等於 Candidate 固定門檻時，持倉以原明確契約當日收盤價退出，空手則繼續持有現金。到期安全退出優先於 Regime、趨勢與最長持有期，但仍晚於主力契約已改變的退出。
- 任何退出期間不得反手或換約；最早下一個完整訊號期間才能重新進場。
- 持有契約缺少當期或下一期收盤價時以 `held_contract_price_missing` 建立完整性失敗 Run，不得補值、改用主力連續價或其他月份。
- 樣本結束仍有持倉時，以原明確契約最後收盤價退出並扣除單邊成本。
- 結果必須保存逐期 `period_log`、多空完整 `round_trip_log`、持有期間、方向別交易數、勝率、各退出原因、各 Regime 曝險與交易績效，以及無契約替換、無同期間反手、到期不安全零曝險及樣本結束零持倉證據。
- 這仍是歷史研究能力，不提供 Signal、Paper、Risk、Broker、Automation 或 Live 權限。

`tx-bull-pullback-recovery` 額外契約：

- 只接受凍結 Research Hypothesis，不接受正式 Strategy，也不提供 `signal`。
- Regime 固定為 `Bull × Low/Normal/High` 且 `SMA20 > SMA120`；其他狀態、缺漏或衝突一律現金。
- 收盤低於或等於 `SMA20 - 1 ATR14` 時只建立 armed state，不進場；至少下一個完整交易日收盤回升且仍低於或等於 `SMA20 - 0.5 ATR14` 才建立多單。
- 持倉綁定進場時的明確契約，不得換約替代；以回到 SMA20、2 ATR 停損、Regime／趨勢失效、主力契約改變、到期安全或最多 10 個交易日退出。
- armed 或持倉退出當期不得重新進場；樣本結束必須取消 armed 或以原明確契約平倉。
- 結果保存 armed／確認／取消、逐期狀態、完整往返、成本、到期與禁止 Regime 曝險的完整性證據。
- 此 Engine 只為一份已凍結假說提供可否證的歷史探索，不建立 Strategy Library、Paper、Risk、Broker、Automation、Runtime 或 Live 權限。

`tx-sideway-mean-reversion` 額外契約：

- 只接受 Candidate 已凍結 `parameter_space` 內的 `lookback`、`entry_z`、`exit_z`、`stop_z` 與 `max_holding_days`。
- z-score 使用包含訊號當日、但不含任何未來資料的 rolling mean 與樣本標準差。
- 同時間最多一個方向；退出當期只平倉，不得反手，最早下一期才能建立相反方向。
- 新訊號已超過 `stop_z` 時維持現金，不建立一筆一開始就違反停損邊界的部位。
- 持倉退出優先序固定為：Regime 不適用、資料不可用、停損、回到均值、最長持有期間。
- 每次完整往返保存方向、進出日期、持有期間、淨損益與退出原因。
- 樣本結束仍有持倉時，必須納入單邊平倉成本，退出原因記為 `end_of_sample_exit`。
- 必須輸出 `round_trips`、多空往返數、勝率、平均持有天數、停損退出比率與 Regime 退出比率。
- Policy 2.0 Plan 宣告的 `required_metrics` 任一缺失時，Validation 必須拒絕，不得略過。

`tx-sideway-confirmed-reversion` 額外契約：

- Config 只能使用 Candidate 凍結的 `parameter_space`，且必須符合 `exit_z < confirmation_z < arm_z < stop_z`。
- Regime 持續日數只使用當日及以前的歷史標記；評估期開始時可使用暖機期間的 Regime 歷史，但不得帶入暖機期間的部位或 armed state。
- `Sideway × Low/Normal` 連續達到 `minimum_regime_days` 後，極端偏離只能建立 `armed_long` 或 `armed_short`，當期部位仍為零。
- armed state 至少跨一個期間後，z-score 進入事前固定的確認區間才可進場；armed 與進場不得同期間發生。
- armed state 的取消優先序固定為：Regime 不適用、資料不可用、停損邊界、到期、跨越均值。
- `arm_expiry_days` 代表 armed 後最多等待的完整後續訊號期間；達到期限後的下一期先取消，不再確認進場。
- 持倉退出優先序與 Mean Reversion 相同；退出當期不得反手或重新 armed。
- 結果必須保存 `state_log`、armed 次數、多空 armed 次數、確認進場率、平均確認延遲、取消原因、完整往返與退出原因。
- 樣本結束仍為 armed 時記錄 `end_of_sample_arm_cancel`，不產生成本或部位。
- Candidate 有 `data_reuse_policy` 時，Artifact 必須原樣保存並警告同期間不是完全未見資料。

`tx-high-volatility-breakout` 額外契約：

- Config 只能使用 Candidate 凍結的 `entry_lookback`、`exit_lookback`、`atr_lookback`、`atr_stop_multiple` 與 `max_holding_days`，且必須符合 `exit_lookback < entry_lookback`。
- 主力序列必須保留 FinMind 日盤真實 `open`、`max`、`min`、`close`；缺少任一 OHLC 欄位即停止，不得以 close 近似 high／low。
- 進場與退出 Donchian 通道使用訊號日之前的完整交易日，不包含訊號日。
- ATR 使用訊號日及以前的 OHLC 與前一日收盤，不得讀取未來資料。
- `Bull × High` 只允許多單，`Bear × High` 只允許空單；其他、禁止或 uncertain Regime 必須零曝險。
- 持倉退出優先序固定為：反向退出通道、ATR 追蹤停損、最長持有期間、Regime 不再允許、資料不可用；退出當期不得反手。
- 多單追蹤進場後最高收盤、空單追蹤進場後最低收盤，逐日保存通道、ATR、追蹤價、停損價、Regime 與狀態事件。
- 結果必須保存多空完整往返、方向別損益、失敗突破比例、平均持有期、各退出原因、各 Regime 曝險與 OHLC／無未來資料證據。
- Candidate 有 `data_reuse_policy` 時，Artifact 必須原樣保存並警告既有歷史期間不是完全未見資料。

`tx-term-structure-carry` 額外契約：

- Engine 1.46.0 起允許 `return_seeking` 與 `regime_specialist`。前者仍須涵蓋全部確定 Regime；後者可使用事前聲明的非空子集合，但必須保留 uncertain 禁令、未匹配現金退路及 long／short Calendar Spread 雙向能力。`hedge` 仍不允許。
- 使用與 Market CLI 一致的非價差、未過期、正成交量相鄰月份選約；訊號與兩腿標記使用日盤正值 `settlement_price`。
- 每個訊號日的滾動曲線分位只使用該日以前最近的合格觀察；當日與未來資料不得進入參考分布。
- `position = 1` 代表空近月／多次近月的 long Calendar Spread；`position = -1` 代表多近月／空次近月的 short Calendar Spread。
- `cost_points_per_side` 在本策略解讀為「單腿單邊成本」；每次 Calendar Spread 進場或退出固定扣除兩個 leg-side。
- 只有兩腿未平倉量為正，且 `minimum_next_to_near_volume_ratio <= next_volume / near_volume < 1` 時可持有。
- 月份組合改變、流動性失效、資料不完整、Regime uncertain、分位收斂或達最長持有期時退出；退出當期不得反向進場。
- 月份組合改變的訊號期間必須維持現金，最早下一個完整訊號期才能重新進場。
- P&L 必須用原持有的兩個明確契約逐腿標記；任一持有腿缺少下一期有效結算價時以完整性錯誤停止，不得以新月份、補值或未來值替代。
- `held_leg_price_missing` 的錯誤 `details` 必須包含評價日期、near／next 契約、缺失腿與當日可用結算價契約，讓 Backtest Agent 能在不直接讀原始資料下稽核。
- 結果必須保存每日門檻、參考樣本數、兩腿契約、流動性、Regime、Calendar Spread 方向、換月事件、退出原因與完整往返。
- `curve_integrity_evidence` 必須證明參考分布不含當日、兩腿比例固定一比一、單腿裸露為零、持有腿缺價為零及 pair-change 現金期已執行。
- 績效以每日兩腿點數損益除以 near settlement 正規化；尚未代表帳戶權益、SPAN 保證金或實際跨月價差委託成交報酬。
- Candidate 宣告 `product_spec` 時，CLI 必須驗證其 Repository 內路徑、ID、版本及 SHA-256，並把該雜湊納入不可變 Run ID 與 Artifact Evidence。
- TX／TMF 最後交易日只依各自版本化 Product Spec 與本次資料內已驗證的日盤交易日計算：名目日為交割月第三個星期三，休市時取其後最近交易日；不得用契約最後出現日推測。
- `trading_days_to_last_trading_day <= minimum_trading_days_to_expiry`、已到期或日曆無法驗證時，持倉以當日結算價優先退出，空手維持現金，且當期不得重新進場。
- 到期不安全觀察不得進入滾動參考分布；結果必須保存最後交易日、交易日距離、退出／現金次數，並證明到期不安全曝險為零。
- Backtest／Signal 會交叉驗證 Candidate 商品、`--data` 商品、Product Spec 商品與 `point_value_twd`；任一不一致即停止。

`tx-directional-carry` Engine（包含 Schema v4 明確引用此 Engine 的其他 Strategy ID）延用相鄰月份曲線、滾動分位、Product Spec、流動性與到期安全契約，但交易與損益契約不同：

- Engine 1.15.0 起允許 `return_seeking` 與 `regime_specialist`；前者仍須涵蓋全部確定 Regime，後者可使用事前聲明的非空子集合，但必須保留 uncertain 禁令、未匹配現金退路與 long／short 雙向能力。`hedge` 不得冒用此獨立報酬 Engine。
- 曲線只產生訊號；`position = 1` 代表多一口訊號日明確 near 契約，`position = -1` 代表空一口。
- P&L 必須逐日使用原持有 near 契約的 settlement-to-settlement，不得改用每日主力、新月份或 next 契約。
- `cost_points_per_side` 是單一期貨每一 outright side 成本；每次進場或退出只扣一個 side。
- 月份組合改變、到期不安全、曲線／流動性失效、Regime uncertain 或既定退出成立時，當日結算退出並維持現金期，不得同日反手或換約。
- 原持有 near 契約缺少當日或下一期有效結算價時以 `held_contract_price_missing` 建立不可變 Failed Run；錯誤必須保存評價日、持有契約與當日可用結算契約。
- 結果必須保存方向別往返、明確持有契約、單邊成本、到期不安全曝險、缺價、換月、Regime 與無契約替換證據。

`tx-prior-day-carry-intraday` Engine延用期限結構、Regime、流動性及到期安全契約，但嚴格限制為日內：

- 訊號日只使用該日完整日盤結束以前的資料，訊號套用至下一個可驗證的完整日盤。
- 執行契約固定為訊號日明確near契約；執行日若契約改變、到期不安全或open／close缺失，一律持有現金或完整性失敗，不得替換、補值或使用settlement。
- 多單損益為執行日`close - open`，空單為`open - close`；進場與收盤平倉各扣一個outright side成本。
- 每個執行日日盤收盤後部位固定為零；Artifact必須證明`overnight_exposure_observations=0`與`end_of_day_open_positions=0`。
- `signal`只預覽下一個完整日盤方向與明確契約，不讀取該日open、close或報酬，也不建立委託。
- Engine 1.16.0的Golden Tests包含日盤收盤歸零與執行契約缺價fail-closed。

`tx-taiwan-total-margin-countertrend-crowding-intraday` 是 Research Hypothesis 專用的融資擁擠計算器：

- 唯一融資輸入是 Market CLI 不可變 Snapshot 中的 `MarginPurchaseMoney`；每日必須唯一，且
  `TodayBalance - (YesBalance + buy - sell - Return)` 的保存差額必須可重算、絕對值不超過
  新台幣 2,000 元，昨日餘額必須為正。
- 日融資增幅固定為 `(TodayBalance - YesBalance) / YesBalance`；訊號門檻只使用訊號日前最近
  `reference_observations` 筆合格觀察，不包含訊號日或未來資料。
- 只有融資增幅達 prior-only 上分位、訊號日 TX open-to-close 為負，且訊號日已完成 Regime 是 Bear
  時，才允許下一完整 TX 日盤做空；Bull、Sideway、uncertain 與任何方向衝突都維持現金。
- 執行契約固定為訊號日明確 near 契約；次日換月或到期不安全時持有現金，不得替換契約。
- 有效部位只使用次日日盤 open 到 close，進出各扣一個 outright side 成本，收盤後部位固定為零。
- 資料每日精確定稿時間仍為 `UNKNOWN`，所以結果只供本機探索與淘汰；不提供 Signal、Paper、Risk、
  Broker 或 Live 能力。

`tx-taiwan-total-margin-deleveraging-bear-continuation-intraday` 是 Coverage-only 的 Bear 融資去槓桿計算器：

- 唯一融資輸入同樣是 Market CLI 不可變 Snapshot 中的 `MarginPurchaseMoney`，並沿用唯一日期、會計
  恆等式、昨日餘額為正、次交易日才可使用及歷史定稿時間未知的資料契約。
- 訊號不使用分位或極端門檻。當日 `TodayBalance` 必須低於五個合格觀察日前，且最近五次日變化至少
  三次為負；只使用當日及以前的完整融資觀察。
- 只有 prior-completed Bear Regime 才計為下一完整 TX 日盤空方機會；Bull、Sideway、uncertain、
  換月、到期不安全、日期缺口或價格不完整都不計入。
- Coverage 可依凍結 Config 分列兩段近期窗口，只計同一明確契約、次日日盤可進出且完整歸零的事件。
- 此 Engine 不計算 PnL、不支援 `backtest run` 或 `signal`，也不提供 Strategy Qualification、Paper、
  Risk、Broker、Automation、Deployment 或 Live 能力。

`tx-taiwan-loan-collateral-deleveraging-breadth-bear-continuation-intraday` 是 Coverage-only 的 Bear 擔保借款去槓桿廣度計算器：

- 唯一輸入是 Market CLI 研究 DuckDB 中每日彙總的五類擔保借款餘額收縮廣度；每一日只比較共同存在的四碼股票，至少 100 檔，原始逐檔資料不由 Backtest 讀取。
- 廣度門檻只使用訊號日前最近 252 個完整觀察，至少 126 個，不含訊號日或未來資料；達 prior-only nearest-rank 70% 分位才形成原始訊號。
- 只有 prior-completed Bear Regime 才計為下一完整 TX 日盤空方機會。Bull、Sideway、uncertain、換月、到期不安全、日期缺口或價格不完整都不計入。
- Coverage 分列兩段近期窗口，只計同一明確契約、次日日盤可進出且收盤歸零的事件，不計損益。重複下載的資料列不會增加事件數。
- 此 Engine 不支援 `backtest run` 或 `signal`，也不提供 Strategy Qualification、Paper、Risk、Broker、Automation、Deployment 或 Live 能力。

`tx-taiwan-margin-maintenance-stress-breadth-bear-continuation-intraday` 是 Coverage-only 的 Bear 融資維持率壓力廣度計算器：

- 唯一現貨輸入是 Market CLI 研究 DuckDB 中 `TaiwanStockMarginMaintenance` 的逐檔完整列；Universe 固定為
  `^[1-9][0-9]{3}$` 四碼證券，每日至少 100 檔，不使用目前市場別回填歷史成分。
- 每日壓力廣度固定為融資維持率嚴格低於 130% 的家數除以合格家數。只有廣度嚴格高於前一個合格觀察，
  且兩個觀察相距不超過四個日曆日，才形成原始壓力擴大事件；不使用分位數或事後極端門檻。
- 只有訊號日明確 TX near 契約 close 低於 open，且 prior-completed Regime 是 Bear，才計為下一完整 TX
  日盤空方機會。Bull、Sideway、uncertain、換月、到期不安全、日期缺口或價格不完整都不計入。
- Coverage 分列兩段事前凍結的近期窗口，只計同一明確契約、次日日盤可進出且收盤歸零的事件，不計損益；
  Provider 缺日不補值且固定空手。
- FinMind 逐檔維持率不是投資人整戶信用帳戶維持率，只能作壓力代理值，不得宣稱實際追繳戶數或立即斷頭。
  此 Engine 不支援 `backtest run` 或 `signal`，也不提供 Strategy Qualification、Paper、Risk、Broker、
  Automation、Deployment 或 Live 能力。

`tx-taiwan-securities-lending-fee-crowding-sideway-rebound-intraday` 是 Research-only 的 Sideway 借券費率擁擠反彈計算器：

- Market CLI DuckDB 先將每檔同日借券成交依成交量加權費率，再取至少 100 檔四碼證券的跨股票中位數。
- 每日門檻只使用前 252 個合格觀察、至少 126 個，訊號日與未來不進參考；中位費率達 nearest-rank
  prior-only 70% 分位才形成原始訊號。
- 只有 prior-completed Sideway Low／Normal 允許下一完整 TX 日盤做多；其他 Regime、換月、到期
  不安全、日期缺口或 OHLC 不完整都保持現金。
- 進場為次日日盤 open，380 點停損優先，否則同日 close 歸零；成本固定由 Config 指定每邊 6 或 8 點。
- Coverage 與 Run 保存兩段近期事件、成本後損益、最大贏家剔除、Regime 分解與零隔夜完整性。本機結果
  只供探索；不提供 Signal、Paper、Risk、Broker、Automation、Deployment 或 Live 能力。

`tx-taiwan-margin-short-covering-breadth-bear-rebound-intraday` 是 Coverage-only 的 Bear 融券回補反彈計算器：

- 唯一現貨訊號是 Market CLI 不可變 Snapshot 的四碼證券融券回補廣度；每檔只比較
  `MarginShortSalesShortCovering` 與 `MarginShortSalesShortSales`，兩者相等不進方向分母，借券欄位不得使用。
- 每日至少要有 100 檔活躍證券，且回補家數必須嚴格多於新增融券家數；不使用分位或極端尾端門檻。
- 只有訊號日 TX open-to-close 為正且 prior-completed Regime 是 Bear，才計為下一完整 TX 日盤多方機會；
  Bull、Sideway、uncertain、換月、到期不安全、日期缺口或價格不完整都不計入。
- Coverage 分列兩段事前凍結的近期窗口，只計同一明確契約、次日日盤可進出且收盤歸零的事件，不計損益。
- 此 Engine 不支援 `backtest run` 或 `signal`，也不提供 Strategy Qualification、Paper、Risk、Broker、
  Automation、Deployment 或 Live 能力。只有 Coverage 達標後才可另行新增凍結規則的績效能力。

`tx-taiwan-leveraged-inverse-etf-attention-sideway-reversal-intraday` 是 Coverage-only 的 Sideway 雙向反轉計算器：

- 唯一注意力輸入是 00631L 與 00632R 的 `Trading_money`；不使用成交量、價格或申購贖回資料，也不把成交金額稱為資金流。
- 每日 00631L 占比只和前 252 個完整配對日比較，使用 nearest-rank p20／p80，嚴格小於或大於才算極端，訊號日不進入自己的參考窗。
- 00631L 過熱且 TX 訊號日上漲，下一完整日盤做空；00632R 相對過熱且 TX 訊號日下跌，下一完整日盤做多。只有 prior-completed Sideway Low／Normal 可計入。
- Coverage 只數同一明確契約、次日 open／close 完整、日期跳空不超過四天且到期安全的事件，分列多空及兩段近期窗口，不計損益。
- 此 Engine 不支援 `backtest run` 或 `signal`。達標後才可另行新增績效能力；本機結果不得授予 Strategy、Paper、Risk、Broker 或 Live 權限。

`tx-taiwan-down-turnover-capitulation-intraday` 是 Research Hypothesis 專用的 Bear 恐慌賣壓反彈計算器：

- 唯一現貨訊號是 Market CLI 不可變 Snapshot 的四碼證券下跌成交金額占比；平盤成交金額不進入方向分母，
  每日方向證券至少 100 檔，且所有金額、家數與占比都必須可重算。
- 上分位門檻只使用訊號日前最近 252 筆合格觀察，至少 126 筆，不含訊號日或未來資料。
- 只有占比達 prior-only 80% 上分位、訊號日 TX open-to-close 為負，且已完成 Regime 是 Bear 時，
  才允許下一完整 TX 日盤做多；其他 Regime 與條件不符時保持現金。
- 執行契約固定為訊號日明確 near 契約；次日換月或到期不安全時持有現金。有效部位只使用次日日盤
  open 到 close，進出各扣一個 outright side 成本，收盤後固定歸零。
- 本地結果只供探索與淘汰。進入正式 Strategy Library 或 Experimental Paper 前，仍須在 Development
  以相同凍結資料契約重跑；此 Engine 不提供 Signal、Paper、Risk、Broker 或 Live 能力。

`tx-taiwan-top10-turnover-concentration-intraday` 是 Research Hypothesis 專用的成交集中延續計算器：

- 唯一現貨訊號是 Market CLI 不可變 Snapshot 的四碼證券前十大成交金額占比；每日正成交證券至少
  100 檔，前十大固定正好 10 檔，總額、前十大額、占比與 HHI 都必須符合資料契約。
- 上分位門檻只使用訊號日前最近 252 筆合格觀察，至少 126 筆，不含訊號日或未來資料。
- 只有占比達 prior-only 80% 上分位、訊號日 TX open-to-close 與 Regime 同向時才交易：Bull 上漲
  次日做多，Bear 下跌次日做空；Sideway、uncertain 與方向衝突都保持現金。
- 執行契約固定為訊號日明確 near 契約；次日換月或到期不安全時持有現金。有效部位只使用次日日盤
  open 到 close，進出各扣一個 outright side 成本，收盤後固定歸零。
- 本地結果只供探索與淘汰。進入正式 Strategy Library 或 Experimental Paper 前，仍須在 Development
  以相同凍結資料契約重跑；此 Engine 不提供 Signal、Paper、Risk、Broker 或 Live 能力。

`tx-taiwan-day-trading-breadth-overheat-reversal-intraday` 是 Research Hypothesis 專用的當沖過熱反轉計算器：

- 唯一現貨訊號是 Market CLI 不可變 Snapshot 的四碼證券當沖參與家數，除以同日正成交四碼證券家數；
  當沖家數至少 100、正成交家數至少 500，且分子不得大於分母。
- 上分位門檻只使用訊號日前最近 252 筆合格觀察，至少 126 筆，不含訊號日或未來資料。
- 只有參與廣度達 prior-only 80% 上分位且 TX 訊號日方向與 Regime 一致時才反向交易：Bull 上漲
  次日做空，Bear 下跌次日做多；Sideway、uncertain 與方向衝突都保持現金。
- 執行契約固定為訊號日明確 near 契約；次日換月或到期不安全時持有現金。有效部位只使用次日日盤
  open 到 close，進出各扣一個 outright side 成本，收盤後固定歸零。
- Artifact 保存完整往返交易、成本後績效與各 Regime 分解。本地結果只供探索與淘汰；進入正式
  Strategy Library 或 Experimental Paper 前，仍須在 Development 以相同凍結資料契約重跑。
  此 Engine 不提供 Signal、Paper、Risk、Broker 或 Live 能力。

`tx-taiwan-gap-rejection-breadth-intraday` 是 Research Hypothesis 專用的全市場缺口收回計算器：

- 唯一現貨訊號是 Market CLI 不可變 Snapshot 的四碼證券缺口收回比例；顯著跳空固定為前收的
  0.5%，且該方向當日至少要有 50 檔跳空證券。
- 上分位門檻只使用訊號日前最近 252 筆同方向且家數合格的觀察，至少 126 筆，不含訊號日或未來資料。
- 兩條候選完全分開：Bull 中向下跳空廣泛收回只允許次日做多；Bear 中向上跳空廣泛跌回只允許
  次日做空。其他 Regime、方向衝突或資料不完整都保持現金。
- 執行契約固定為訊號日明確 near 契約；次日換月、跨過長假或到期不安全時持有現金。有效部位
  只使用次日日盤 open 到 close，進出各扣一個 outright side 成本，收盤後固定歸零。
- Artifact 保存完整往返交易、成本後績效、最佳交易剔除結果與各 Regime 分解。本地結果只供探索與
  淘汰；進入正式 Strategy Library 或 Experimental Paper 前，仍須在 Development 以相同凍結
  資料契約重跑。此 Engine 不提供 Signal、Paper、Risk、Broker 或 Live 能力。

`tx-foreign-positioning-agreement-multiday` 是 Coverage-only 的外資期貨／選擇權同向多日計算器：

- 完全重用 `tx-foreign-positioning-global-intraday` 的 prior-only 外資 TX 期貨部位、部位變化、外資
  TXO 方向確認與開盤缺口門檻；不得修改 126／252 暖身、70% 分位或雙向映射。
- 原始訊號成立且前一完整 Regime 可辨識、上一夜選定契約與日盤契約相符、距到期至少 8 個交易日，
  才可建立一口部位。中性日持有，完整反向訊號只平倉且當日不得反手。
- 部位最多持有 5 個交易日；允許並單獨計數週末或休市跨越，不加碼、不換約。明確契約改變或
  Regime 變成 uncertain 時退出，永不替換 held contract。
- Coverage 只計非重疊完整 round trip、方向、窗口、Regime、休市跨越與退出原因。它驗證固定停損
  參數但不讀取進場後價格、不判斷停損觸及，也不計算報酬、PnL、勝率、Sharpe 或最佳交易。
- 此 Engine 不提供 `run`、Signal、Strategy Qualification、Paper、Risk、Broker、Automation、
  Deployment 或 Live 能力。Coverage 通過只允許之後另案實作績效引擎。

`tx-taiwan-large-holder-exit-diffusion-multiday` 是 Coverage-only 的 Bear 大戶撤退擴散計算器：

- 唯一現貨輸入是 Market CLI 不可變 Snapshot 的四碼證券每週大戶持股比例；大戶固定為持股級距
  下限高於 400,000 股，任何 Provider 調整列只用來驗證分布完整性，不進入大戶比例。
- 只比較相隔 5 至 10 個日曆日的相鄰完整報告，股票母體固定為兩週共同存在的四碼證券，至少
  500 檔；個股大戶比例週減至少 0.5 個百分點才計為撤退。
- 市場撤退比例門檻只使用當週以前最近 52 個合格觀察、至少 26 個觀察的 80% 分位；當週與未來
  資料不進入自己的門檻。報告日加兩個日曆日後，才可在第一個完整 TX 日收盤使用。
- 只有已完成 Bear Regime 可建立一口空單；最早遇到 Bear 結束、下一個可用週訊號低於自己的
  prior-only 門檻、明確契約改變、到期不安全或持有十個交易日即退出。持有中不得重複進場或換約。
- Coverage 只計完整、不重疊且價格與契約皆可驗證的 round trip，不計算損益。2026-08-24 原候選
  只有 3 筆、recent OOS 2 只有 1 筆，未通過事前 30／8 門檻，所以 Engine 不提供 `run`、Signal、
  Strategy Qualification、Paper、Risk、Broker、Automation、Deployment 或 Live 能力。

`tx-taiwan-sbl-short-pressure-intraday` 是 Research Hypothesis 專用的 Bear 借券賣出壓力延續計算器：

- 唯一現貨訊號是 Market CLI 不可變 Snapshot 的四碼證券借券賣出淨變化除以當日借券賣出餘額；
  融券欄位與前日餘額不得進入訊號，所有加總值與壓力比率都必須能由每日欄位重算。
- 當日借券賣出餘額合計為零時，該日只保留不可用診斷，不進 prior-only 參考分布、不產生訊號也不交易。
- 上分位門檻只使用訊號日前最近 252 筆合格觀察，至少 126 筆，不含訊號日或未來資料。
- 只有壓力比率達 prior-only 80% 上分位、訊號日 TX open-to-close 為負，且已完成 Regime 同時為
  Bear 與 High 時，才允許下一完整 TX 日盤做空；其他市場狀態都保持現金。
- 執行契約固定為訊號日明確 near 契約；次日換月或到期不安全時持有現金。有效部位只使用次日日盤
  open 到 close，進出各扣一個 outright side 成本，收盤後固定歸零。
- 本地結果只供探索與淘汰。進入正式 Strategy Library 或 Experimental Paper 前，仍須在 Development
  以相同凍結資料契約重跑；此 Engine 不提供 Signal、Paper、Risk、Broker 或 Live 能力。

`tx-prior-day-session-feature-intraday` 是刻意受限的探索計算器：

- 每個 Candidate 只能選 `prior_return`、`close_location` 或 `volume_confirmed_return` 其中一種主訊號，並事先固定 `continuation` 或 `reversal`；兩個方向視為兩次不同試驗。
- 觸發門檻只使用訊號日前的 rolling strength percentile。成交量確認使用當日量除以前期平均量；當日與未來資料不進入自己的參考門檻。
- 最多再套用 Candidate 既有的一組 Regime eligibility；不能加入任意公式、第二主訊號或廣泛參數掃描。
- Candidate 必須在每個適用 Regime 事先固定允許 `long`、`short` 或兩者；不在允許範圍內的原始方向固定轉為現金，並記錄 `direction_filter_cash_observations`。
- 執行契約固定為訊號日明確 near 契約。次日換月或到期不安全時持有現金；有效部位缺少 open／close 時 fail closed；每日日盤收盤固定歸零。
- Engine 1.23.0 的測試涵蓋未來資料不變性、當日排除、固定方向映射、事前曝險方向限制、成交量條件、換月現金與日盤歸零。

`tx-prior-day-minute-structure-intraday` 是獨立的研究專用分鐘計算器：

- 資料只來自 Market CLI 的 immutable Shioaji `FuturesKbars1m` Snapshot；`TXFR1` 每日必須是完整 300 根，`TXFR2` 永不進入訊號。
- 支援的固定 family 為 `late_session_volume_momentum` 與 `failed_opening_drive_continuation`；Candidate 必須事先固定 `continuation` 或 `reversal`，不得看到結果後在同一 Candidate 反向。
- 所有 expanding percentile 只使用訊號日前的完整日；當日不進入自己的門檻，缺日不補值。交易日相鄰關係由 Market CLI 的已驗證日曆資料決定，任何碰到缺日的 signal/execution pair 都跳過。
- `start_date`／`end_date` 決定可讀取的歷史與暖機資料；`evaluation_start_date`／`evaluation_end_date` 可將績效嚴格限制在 OOS window，較早資料只供 prior-only reference。
- 有效部位只使用次完整日 08:46 bar open 到同日 13:45 bar close，進出各扣一個 outright side 成本；Artifact 固定證明沒有補值、沒有 TXFR2 訊號、沒有未來參考且收盤部位為零。

`tx-same-day-opening-intraday` 是 Research Hypothesis 專用的同日分鐘計算器：

- `observation_minutes` 完成後才形成訊號，最早只能使用下一根一分鐘 K 棒的 open 進場；門檻的 prior distribution 不包含當日。
- 可選擇綁定一個版本化的日頻 Regime Specification 與一個單一方向 Specialist Gate；Gate 只接受 Bull-long 或 Bear-short，且 Low／Normal／High 波動都適用，Sideway、uncertain、相反 Regime 或相反開盤訊號固定為現金。
- Regime Gate 固定使用交易日前一個完整交易日的標籤；不得使用交易日當天尚未完成的日線 close、當日 Regime 或未來 Regime。Artifact 會逐日保存 Regime 資訊日期、方向、波動、Gate 理由與禁止狀態零曝險證據。
- 支援 opening impulse、opening range close location、opening volume expansion 與 failed opening drive 四種固定 family；方向、觀察時間、退出與保護倍數都必須寫在凍結假說內。
- Engine 3.6.0 起另支援 `opening_range_breakout` family（研究批次 2，`workspace/plans/2026-10-30-research-batch-2.md` C2）：`observation_minutes` 根 K 棒形成區間高低點後，從下一根起到 `latest_trigger_time`（含）為止，第一根 close 嚴格高於區間高點為多方訊號、嚴格低於區間低點為空方訊號；等於邊界不算。進場固定在觸發 K 棒的下一根 open；`latest_trigger_time` 之後出現的突破一律放棄。此 family 不用 prior-distribution 門檻，假說不得帶 `feature_percentile`、`minimum_prior_observations` 或區間倍數停損／停利；必須寫 `signal_direction: continuation`、`stop_rule: nearer_of_opening_range_opposite_side_and_protective_points`、正的 `protective_stop_points`，以及 `exit: {type: fixed_time_close, time: HH:MM}`（時間必須晚於 `latest_trigger_time`、不晚於 13:45）。停損價＝多單取 `max(區間低點, 進場價 − protective_stop_points)`、空單取 `min(區間高點, 進場價 + protective_stop_points)`；同根碰停損仍停損優先、跳空越過停損以 open 成交。持有部位當日缺少 `fixed_time_close` 那根 K 棒時硬失敗。Artifact 逐日保存 `opening_high`／`opening_low`、`breakout_trigger_timestamp`、`breakout_trigger_clock` 與每筆 `stop_price`。Regime Gate、Shioaji／FinMind 來源規則與零隔夜契約與其他 family 相同。
- Engine 3.7.0 起另支援 `settlement_day_closing_continuation` family（研究批次 3，`workspace/plans/2026-10-31-research-batch-3.md` N2）：假說必須寫 `trading_day_filter: monthly_settlement_day`，Engine 以已驗證日盤交易日曆算出每月第三個星期三、遇休市順延到同月下一個交易日，其餘交易日固定現金並計入 `trading_day_filter_cash_observations`。訊號＝`observation_minutes` 根 K 棒完成時 close 相對 08:46 open 的方向（相等為現金），不用 prior-distribution 門檻；假說不得帶 `feature_percentile`、`minimum_prior_observations`、`latest_trigger_time` 或區間倍數停損／停利，必須寫 `signal_direction: continuation`、`stop_rule: protective_points`、正的 `protective_stop_points` 與 `exit: {type: fixed_time_close, time: HH:MM}`。進場固定在觀察窗結束後下一根 open（255 根即 13:01），停損價＝進場價 ∓ `protective_stop_points`，同根碰停損仍停損優先、跳空越過以 open 成交；持有部位當日缺少 `fixed_time_close` 那根 K 棒時硬失敗。到期月在結算日 13:30 停止交易，FinMind／Shioaji 的 R1 列從 13:31 起已換成次月，所以 `exit.time` 不得晚於 13:30 才能保證整筆在到期月成交（Engine 不檢查，由凍結假說負責）。結算價是 13:00–13:30 現貨指數成交價算術平均，與期貨 13:30 那根 close 不同，結論須揭露。Artifact 逐日保存 `settlement_day`，`minute_integrity_evidence` 另含 `trading_day_filter`、`trading_day_filter_cash_observations` 與 `monthly_settlement_days_in_calendar`。`trading_day_filter` 只定義在此 family，其他 family 帶此欄位即拒絕。

### `tx-daily-event-multiday`（1.4.0，研究批次 4／5／6／7）

`tools/backtest/lib/daily_event_multiday.py`。假說 `parameters` 必須**剛好**含該 family 的凍結欄位，多一個或少一個都拒絕（`daily_event_parameters_invalid`）；帶 `regime_spec` 或 `regime_eligibility` 即拒絕（`daily_event_regime_forbidden`）。各 family 共用：`protective_stop_points`（>0）、`minimum_trading_days_to_expiry`（≥0）；進場固定在執行日日盤 open，最後一個持有日日盤 close 歸零（`fixed_window_close`）；停損價＝進場價 ∓ 停損點，逐日以 low（多）／high（空）判定，進場日之後若 open 已越過停損則以 open 成交，同日停損優先於固定出場；視窗內 `contract` 變動（`contract_roll_inside_window`）、`trading_days_to_last_trading_day` 為空（`expiry_unverified`）或出場日距到期少於下限（`expiry_too_close`）都不進場並計入 `metrics.events_skipped`；持倉期間不加碼、不重新進場。1.1.0 起，計畫出場日落在評估結束日之後的事件**仍然進場**（進場決策不依賴視窗是否完整），持有到評估窗內最後一個交易日後以 `evaluation_window_truncated` 收掉，這類 trip 只寫進 `truncated_round_trip_log` 與 `metrics.truncated_round_trips`，不計入 `round_trip_log` 與任何損益指標（1.0.0 的 `window_beyond_evaluation_end` 跳過已移除；對完整視窗的 Run 指標不變）。到期距離：資料截止後才到期的 near 契約，`apply_contract_expiry_calendar` 會留空（`future_unverified`），本引擎改以名目第三個週三前的平日數估算（`expiry_calendar_status: future_nominal_weekday_estimate`，不扣休市日、`verified_last_trading_day` 保持空），讓進場決策只依賴日曆而不依賴截止日之後的資料列；否則 `bias-check` 在每個出場日切點都會因為少一筆進場而誤判 lookahead。只影響資料末段契約的列，對完整視窗的 Run 指標不變；Signal／Paper 路徑照舊以官方年度日曆驗證。

- `turn_of_month`：`direction: long`、`entry_day: last_trading_day_of_month`、`exit_trading_day_of_next_month: N`。以資料本身的日盤交易日為日曆：某日的下一個交易日落在不同月份即為「月末最後一個交易日」（休市順延自然成立），當日 open 做多，次月第 N 個交易日 close 歸零；資料最後一日無法判定月末，不進場，且該列 `period_log` 標 `undecidable_at_data_end: true`，讓 `bias-check` 只把截斷日那一列排除比對（見 bias-check 說明）。
- `put_call_oi_ratio_extreme`：`direction: contrarian`、`ratio_field: put_call_open_interest_ratio`、`lookback_observations`、`upper_percentile`、`lower_percentile`（0 < lower < upper < 1）、`holding_trading_days`。訊號只用**前一個交易日**的報告：該日比值相對更早 `lookback_observations` 個報告的「嚴格小於」比例 ≥ upper 做多、≤ lower 做空；前一交易日沒有報告（`report_missing_for_prior_trading_day`）或歷史不足（`lookback_history_insufficient`）即現金。資料來源 `TXO-PUT-CALL` 官方檔沒有公布時間（`qualification_eligible=false`），結果只能是探索證據。
- `pre_holiday`（1.2.0，研究批次 5 H1）：`direction: long`、`entry_day: last_trading_day_before_weekday_closure`、`exit_trading_days_after_reopen: N`。以資料本身的日盤交易日為日曆：某日與下一個交易日之間若夾著至少一個週一至週五的非交易日，該日即為「休市前最後交易日」（週末不算，連續多日休市只算一個事件；臨時休市自然成立，資料缺日也會被當成休市，結論須揭露）。當日 open 做多，休市後第 N 個交易日 close 歸零；資料最後一日無法判定，`period_log` 標 `undecidable_at_data_end: true`。`round_trip_log` 另含 `closure_weekdays` 與 `reopen_date`。
- `night_volume_burst`（1.2.0，研究批次 5 V1）：`direction: short`、`lookback_sessions`、`volume_percentile`（0 < p < 1）、`price_filter: close_below_open`、`holding_trading_days`。訊號只用**前一個交易日**的已完成夜盤（FinMind `TaiwanFuturesDaily` after_market 列，依當夜最大量選近月：open、close、volume），不讀分鐘棒：該夜成交量相對更早 `lookback_sessions` 個已完成夜盤的「嚴格小於」比例 ≥ `volume_percentile`，且夜盤 close 嚴格低於 open，且夜盤近月等於執行日近月，才在執行日日盤 open 做空，持有 `holding_trading_days` 個 session。前一交易日沒有夜盤列（`night_session_missing`）、歷史不足（`lookback_history_insufficient`）或契約不一致（`night_contract_mismatch`）計入 `events_skipped`；量未達分位（`volume_not_extreme`）或夜盤未收低（`night_close_not_below_open`）只記在 `period_log`。缺 open／close／volume 的夜盤列不補值、不入歷史，計入 `metrics.night_rows_dropped`；`metrics.night_sessions_available` 為可用夜數。`holding_trading_days: 1` 時 `integrity.overnight_exposure` 為 false。
- 訊號來源（1.3.0）：`basis_deviation` 與 `option_iv_spread` 的訊號一律取 TX（近月期貨、加權指數、TXO），即使執行商品是 TMF。Config 可加 `signal_history_start_date`（不得晚於 `start_date`），讓訊號輸入從更早日期載入以暖好回看；執行列仍只從 `start_date` 起。訊號日是執行日的前一個執行列日期；該日不在 TX 訊號日曆（`signal_session_missing`）或兩者之間夾著 TX 交易日（`signal_session_gap`）都計入 `events_skipped`。
- `basis_deviation`（1.3.0，研究批次 6 B1）：`direction: long`、`basis_price_time: "13:30"`、`baseline_sessions`、`lookback_signals`、`deviation_percentile`（0 < p < 1）、`holding_trading_days`。每個 TX 日盤交易日的價差＝TX R1 分鐘棒中時間戳 13:30 那根的 close（`--minute-source`；批次 6 用 `finmind-tick`）− 同日加權指數價格指數 close（`market` dataset `TAIEX-PRICE-INDEX`，不是報酬指數）。偏離＝價差 − 前 `baseline_sessions` 個交易日價差的平均；這些天與當日的 13:30 棒 `contract_date` 必須相同（否則 `basis_contract_mismatch`），任一天缺分鐘棒或缺指數即 `basis_input_missing`。分位＝當日偏離相對更早 `lookback_signals` 個有效偏離的「嚴格小於」比例，不含當日；≤ `deviation_percentile` 且訊號合約等於執行日近月，才在執行日日盤 open 做多，持有 `holding_trading_days` 個 session；歷史不足為 `lookback_history_insufficient`；未達分位（`deviation_not_extreme`）只記在 `period_log`。`round_trip_log` 另含 `basis_points`、`basis_deviation_points`、`percentile_rank`、`basis_futures_contract`；`metrics.basis_signal_days`、`metrics.valid_deviations`。
- `option_iv_spread`（1.3.0，研究批次 6 B2）：`directions: [long, short]`、`option_contract: nearest_monthly`、`minimum_option_calendar_days`、`maximum_option_calendar_days`、`moneyness_band`、`minimum_leg_volume`、`minimum_pairs`、`risk_free_rate`、`lookback_sessions`（≥2）、`z_threshold`（>0）、`holding_trading_days`。每個 TX 日盤交易日取距到期 ≥ 下限日曆日的最近月選（6 碼契約；週選列不納入，計入 `metrics.weekly_option_rows_excluded`）；最近者超過上限即 `option_contract_unavailable`。到期日為第三個週三，休市則順延到 TX 日曆下一個交易日。標的 F＝同到期月份 TX 契約當日日盤 close（缺即 `option_underlying_missing`）。同履約價買權與賣權 `close` 都 >0、`volume` 都 ≥ 下限、且 |K/F − 1| ≤ `moneyness_band` 才成對；以 Black-76（r＝`risk_free_rate`，T＝日曆日／365）在 [0.01, 3.0] 二分法反解兩邊隱含波動（價格容差 1e-6、最多 200 次），任一腿無解即整組丟棄並計入 `metrics.iv_unsolvable_legs`。VS＝Σ w·(IV_call − IV_put)／Σ w，w＝min(買權量, 賣權量)。有效配對少於 `minimum_pairs` 為 `option_pairs_insufficient`。z＝(VS − 前 `lookback_sessions` 個有效 VS 的平均)／其樣本標準差（n−1），不含當日；標準差為 0 為 `spread_dispersion_zero`；z ≥ 門檻做多、z ≤ −門檻做空，其餘 `spread_not_extreme` 只記在 `period_log`。`round_trip_log` 另含 `iv_spread`、`z_score`、`option_contract`、`option_calendar_days`、`option_pairs`、`underlying_futures_close`；`metrics.valid_spreads`。選擇權日線 close 沒有最後成交時間，可能早於期貨 close，結果只能是探索證據。`holding_trading_days: 1` 時 `integrity.overnight_exposure` 為 false。
- `channel_breakout`（1.4.0，研究批次 7 T1）：`direction: long`、`entry_channel_sessions`、`exit_channel_sessions`、`maximum_holding_trading_days`。唯一的可變長度持有 family，不適用上面的固定窗與 `contract_roll_inside_window` 規則。訊號序列是 TX 日盤 front series（當日成交量最大的契約；TMF 執行時也一樣，可用 `signal_history_start_date` 提前暖機），換月的價格跳動照實進入通道。交易日 D 的 close 嚴格高於 D 之前 `entry_channel_sessions` 列的最高 high 為 `signal_long`（等於不算，`no_breakout` 只記在 `period_log`；歷史不足為 `lookback_history_insufficient`），在 D 的下一個執行交易日日盤 open 做多；進場日 `trading_days_to_last_trading_day` 為空（`expiry_unverified`）或 ≤ `minimum_trading_days_to_expiry`（`expiry_too_close`）不進場。持有中逐日依序判定：前一日已觸發的通道出場在當日 open 成交（`channel_exit`）→ 保護停損（進場日之後的跳空以 open 成交，`stop_loss`）→ 距到期 ≤ 下限在當日 close 出場（`expiry_safety_exit`）→ 持有滿 `maximum_holding_trading_days` 個 session 在當日 close 出場（`max_holding_exit`）→ 當日 close 嚴格低於當日之前 `exit_channel_sessions` 列的最低 low 則標記次日 open 出場。持倉中出現的新突破不計；出場當日的 close 可以是下一筆的突破訊號。持倉中契約改變（理論上已被到期安全出場排除）以 `daily_event_channel_roll_while_held` 硬失敗。評估窗結束仍持倉以 `evaluation_window_truncated` 收掉、不計入指標。`round_trip_log` 另含 `signal_close`、`entry_channel_high`、`exit_channel_low`、`missing_exit_channel_flags`；`metrics.channel_signal_days`、`metrics.breakout_signal_days`。

Artifact `result.round_trip_log` 每筆含 `entry_date`、`exit_date`、`exit_reason`、`stop_price`、`held_contract`、`holding_sessions`、`net_pnl_points` 與事件欄位（`event_month` 或 `put_call_open_interest_ratio`／`percentile_rank`），可直接交給 `backtest retail-gates`；`period_log` 逐日記錄 cash／holding／entry 與原因；`integrity.overnight_exposure` 為 true。Engine 不進 Agent Signal 與 Go Runtime 交易路徑。

### `tx-night-us-open-continuation-intraday`（1.0.0，研究批次 7 N1）

`tools/backtest/lib/night_us_open_intraday.py`，只接受凍結 Research Hypothesis（`RESEARCH_ONLY_ENGINES`），帶 `regime_spec` 或 `regime_eligibility` 即拒絕（`night_us_open_regime_forbidden`）。`parameters` 必須**剛好**含 `us_open_clock: new_york_0930`、`observation_minutes`（1～300）、`lookback_nights`、`magnitude_percentile`（0 < p < 1）、`directions: [long, short]`、`exit: night_session_close`、`protective_stop_points`（>0），否則 `night_us_open_parameters_invalid`。

- 輸入：TX 夜盤分鐘棒（`load_minute_market(..., session="night")`，`--minute-source`；批次 7 用 `finmind-tick`），執行商品不是 TX 時另讀該商品夜盤分鐘棒；US-RISK（`official-us-close` GlobalDailyClose）的日期集合當美股交易日曆，不讀價格。`signal_history_start_date` 可讓 TX 夜盤與美股日曆提前暖機；TMF 夜盤只從 `start_date` 讀。
- 時點：夜盤以開盤日曆日 D 為鍵（15:00～隔日 05:00）。美股開盤 U＝紐約 09:30 換算台北時間，美國夏令時間（2007 年起：3 月第二個週日到 11 月第一個週日）為 21:30，其餘 22:30；換算是純函式，不讀系統時區資料庫。分鐘棒以結束時間標記，所以「U 那根」close＝美股開盤當下價格，「U＋`observation_minutes` 那根」close＝觀察窗結束價格，進場在下一根（U＋`observation_minutes`＋1 那根）的 open，出場在 05:00 那根 close（`night_session_close`）。
- 訊號：D 不在美股日曆為 `us_market_closed`（不進回看歷史）；U 或觀察棒缺為 `signal_bar_missing`。r＝觀察 close ÷ U close − 1；|r| 相對更早 `lookback_nights` 個有效夜晚 |r| 的「嚴格小於」比例 ≥ `magnitude_percentile` 才出手，不含當夜；歷史不足為 `lookback_history_insufficient`；未達門檻 `move_not_large`、r＝0 `move_zero` 只記在 `period_log`。r > 0 做多、r < 0 做空。
- 執行：執行商品當夜缺為 `execution_night_missing`，進場棒到 05:00 不完整為 `execution_bar_missing`；TX 的 U 棒與觀察棒 `contract_date` 不同，或與執行商品進場棒的 `contract_date` 不同，為 `night_contract_mismatch`；持有中契約改變硬失敗（`night_us_open_roll_while_held`）。停損價＝進場價 ∓ `protective_stop_points`，逐根以 low（多）／high（空）判定，進場棒之後的跳空以該根 open 成交。
- Artifact：`round_trip_log` 每筆含 `entry_date`／`exit_date`（皆為夜盤鍵 D）、`entry_timestamp`、`exit_timestamp`、`us_open_taipei`、`reference_close`、`observation_close`、`move`、`percentile_rank`、`signal_contract`、`held_contract` 與 `net_pnl_points`，可直接交給 `backtest retail-gates`；`metrics.us_market_closed_nights`、`metrics.signal_nights_available`；`integrity.overnight_exposure` 為 false。FinMind 逐筆聚合的夜盤分鐘棒只能是探索證據。Engine 不進 Agent Signal 與 Go Runtime 交易路徑。
- 固定持有從進場 K 棒起算；`day_close` 最晚在 13:45 close 歸零。任一結果的 `end_of_day_position` 固定為 0。
- 同一根 K 棒同時碰到停損與停利時保守採停損優先；持倉後若跳空越過保護價，以該 K 棒 open 成交，不假設能成交在較佳的保護價。
- Artifact 明示資訊截止、進出時間、方向別損益、退出原因、無未來參考與零隔夜曝險；此 Engine 不提供 Signal、Paper、Risk、Broker 或 Live 能力。

### `tx-day-session-short-intraday`（1.0.0，研究批次 8 D1／D2）

`tools/backtest/lib/day_session_short_intraday.py`，只接受凍結 Research Hypothesis（`RESEARCH_ONLY_ENGINES`），帶 `regime_spec` 或 `regime_eligibility` 即拒絕（`day_short_regime_forbidden`）。兩條規則都只做空、1 口、不留倉；`parameters` 必須**剛好**含該規則的凍結欄位，否則 `day_short_parameters_invalid`。

- 輸入：TX 日盤分鐘棒（`load_minute_market`，`--minute-source`；批次 8 用 `finmind-tick`），執行商品不是 TX 時另讀該商品日盤分鐘棒；TX 日線 front series（當日日盤成交量最大的契約），可用 `signal_history_start_date` 提前載入日線暖機，分鐘棒只從 `start_date` 讀。結算日＝每月第三個週三，休市順延到同月下一個交易日（日曆取 TX 日線日期）。
- 時點：分鐘棒以結束時間標記，日盤開盤價＝08:46 那根 open；「09:00 價格」＝09:00 那根 close；進場一律在訊號棒的下一根 open，出場在 `exit_time` 那根 close。
- `opening_weakness_short`（D1）：`rule`、`direction: short`、`ma_sessions`、`observation_minutes`、`exit_time`、`settlement_exit_time`（不晚於 13:30）、`protective_stop_points`。前一完整日 close ＜ 最近 `ma_sessions` 個日 close 的平均（含前一日、不含當日），且 08:45＋`observation_minutes` 那根 close ＜ 當日開盤價（相等不算）才進場；結算日改在 `settlement_exit_time` 出場。原因：`prior_close_not_below_ma`、`opening_not_weak` 只記 `period_log`；`lookback_history_insufficient`、`signal_bar_missing`、`signal_contract_changed` 計入 `events_skipped`。
- `late_drop_short`（D2）：`rule`、`direction: short`、`signal_time`、`drop_fraction`（0 < d < 1）、`exit_time`、`protective_stop_points`、`exclude_opening_weakness: {ma_sessions, observation_minutes, protective_stop_points}`。結算日固定現金（`settlement_day`）；`signal_time` 那根 close ≤ 前一完整日 close ×（1 − `drop_fraction`）才進場，未達為 `drop_not_reached`；前一日日線契約與當日訊號棒契約不同為 `prior_close_contract_mismatch`。同日 D1 條件成立且 D1 部位到 `signal_time` 那根仍未停損時不進場（`opening_weakness_position_open`，`metrics.opening_weakness_exclusion_days`）。
- 執行：停損價＝進場價＋`protective_stop_points`，逐根以 high 判定；進場棒碰到以停損價成交，之後的棒 open 已越過以 open 成交。執行商品當日缺為 `execution_day_missing`，進場到出場棒不完整為 `execution_bar_missing`，執行契約與 TX 訊號契約不同為 `execution_contract_mismatch`；持有中契約改變硬失敗（`day_short_roll_while_held`）。
- Artifact：`round_trip_log` 每筆含 `entry_timestamp`、`exit_timestamp`、`settlement_day`、`prior_close`、訊號欄位（D1 `prior_close_ma`、`session_open`、`observation_close`；D2 `drop_threshold`、`signal_close`）、`signal_contract`、`held_contract` 與 `net_pnl_points`，可直接交給 `backtest retail-gates`；`metrics.net_pnl_points_by_year`、`metrics.settlement_days_in_calendar`；`integrity.overnight_exposure` 為 false。FinMind 逐筆聚合的分鐘棒只能是探索證據。Engine 不進 Agent Signal 與 Go Runtime 交易路徑。

`tx-prior-day-price-shock-intraday-reversal` Engine 使用相同的明確 near 契約、到期安全與日內執行鏈，但訊號不使用期限結構斜率：

- 訊號日價格方向固定為該日明確 near 契約的 `close / open - 1`；正報酬衝擊映射為次日日盤空單，負報酬衝擊映射為次日日盤多單，零報酬維持現金。
- 訊號日真實波幅固定為 `max(high-low, abs(high-previous_close), abs(low-previous_close))`；`previous_close` 必須是同一明確契約在訊號日前最後一個已知日盤 close。
- 衝擊門檻是訊號日前最近 `reference_observations` 個合格觀察之絕對日內報酬 `shock_percentile`；ATR 基準是訊號日前最近 `atr_lookback` 個合格真實波幅的算術平均。當日與未來觀察均不得進入兩個參考分布。
- 只有 `abs(intraday_return) >= shock_boundary` 且 `true_range / prior_atr >= minimum_true_range_atr_ratio` 時才形成反轉原始訊號；任一參考分布未暖機完成、資料不完整、Regime 不適用或 uncertain 時維持現金。
- Config 必須事前凍結 `reference_observations`、`shock_percentile`、`atr_lookback`、`minimum_true_range_atr_ratio`、`minimum_trading_days_to_expiry`、成本、資料期間及評估期間；Candidate 另固定 `minimum_reference_observations`。
- 訊號契約固定為訊號日明確 near 契約。執行日 near 契約改變、選約不完整或到期不安全時維持現金；不得替換、補值或改用新契約。
- 已形成有效部位但執行日明確契約缺少 `open` 或 `close` 時，以 `intraday_contract_price_missing` 建立不可變 Failed Run；不得使用 settlement 或其他契約價格。
- 多單損益為執行日 `close - open`，空單為 `open - close`；進場與收盤平倉各扣一個 outright side 成本，收盤後部位固定為零。
- `signal` 只使用截至 `as-of` 的資料預覽下一個完整日盤方向與明確契約；不讀取未來 open、close、契約變更或報酬，也不建立委託。
- Artifact 必須保存方向別完整往返、衝擊與 ATR 參考樣本數、門檻、真實波幅比、Regime、換月現金、到期安全、缺價、成本、`overnight_exposure_observations=0` 與 `end_of_day_open_position_observations=0`。
- Engine 1.17.0 的 Golden Tests 必須涵蓋正衝擊映射空、負衝擊映射多、門檻不使用當日或未來資料、禁止／uncertain Regime 零曝險、換月與到期不安全現金、執行契約缺價硬失敗，以及每日日盤收盤歸零。

`tx-day-price-shock-cross-session-reversal`沿用價格衝擊訊號，但持有與風險契約獨立：

- 進場固定為訊號日同一明確near契約的夜盤15:00 open；最晚於下一完整日盤13:45 close歸零。
- 下一日曆日若為週末、排定休市或資料顯示長假，固定維持現金，不建立週末或長假曝險。
- 訊號日夜盤與下一日盤必須維持同一明確near契約；換月、到期不安全或契約不一致時維持現金。
- 有效部位缺少夜盤或下一日盤任一OHLC時，以`cross_session_contract_price_missing`建立不可變Failed Run；不得替換契約、補值或使用連續契約。
- 保護性停損在夜盤與下一日盤交易時段內依凍結停損價執行。05:00至08:45不可成交；若下一日盤open已穿越停損，必須以該open保守成交，不得假設停損價成交。
- Artifact分列夜盤、閉市跳空與下一日盤損益，另保存相同訊號05:00歸零基準及增量損益。
- `signal`只使用截至完整日盤收盤的資料，明確輸出05:00後合法目標部位、下一日盤歸零、週末禁令與無未來執行價格。
- Engine 1.20.0 Golden Tests涵蓋分段損益、週末／休市現金、閉市跳空保守成交、契約連續、缺價硬失敗、禁止Regime零曝險與下一日盤歸零。

## Multi-Strategy Portfolio Compare 契約

`portfolio-compare`只讀取已成功完成且具有逐日`period_log`的不可變 Backtest Run，以及在任何比較結果前凍結的 Plan。它不選策略、不調參、不配置資金，也不產生 Signal、Portfolio Proposal、Risk Approval 或委託。

強制規則：

- 至少兩個 Run；每個 Run 的 ID、Strategy ID、版本及 SHA-256 必須與 Plan 完全一致。
- 所有 Run 必須使用相同商品、Market Artifact、Regime Spec 與 Product Spec，且完整性錯誤為空。
- Plan 明確指定共同起訖日；每個 Run 在該區間的`execution_date`集合必須完全一致，不接受缺日、重複日或外插。
- 每日`position`只能是`-1`、`0`或`1`；隔夜曝險與收盤未平倉必須為0。
- 同日兩策略都有部位時，明確契約必須一致；否則以契約衝突停止，不得以主力契約或新月份替代。
- 情境只能使用 Plan 事前列出的確定性規則：`cash_on_overlap`、`agreement_then_cash`或`priority`。禁止逐日挑選事後獲利較高者。
- `agreement_then_cash`在同向重疊時只保留優先序第一個策略的一口部位，反向重疊時持有現金。
- `priority`在重疊時只保留事前固定優先序第一個有效策略；任何情境最大總口數固定為1。
- 帳戶模型使用 Plan 的初始權益、TMF點值、保證金與風險上限，輸出期末權益、總報酬、Sharpe、最大回撤、最差單日與最高保證金使用率。
- 輸出同時保留各策略共同區間基準、重疊／同向／反向／單策略活動日、每日P&L相關性、所有情境結果與事前 Gate。
- 結果只能是`qualified_for_portfolio_agent_review`或`not_qualified`；生命週期與交易效果永遠為`none`。
- Artifact 寫入`workspace/validation/portfolio-comparisons/`且不可覆寫。

## Paper Readiness 契約

`readiness` 只接受已是 `validated_candidate` 的 Strategy 與事前固定 Plan，並且：

- 重新驗證 Enriched Run 與原 Validation 基準的 Strategy、版本、Config、Market、Regime、Product Spec 指紋及核心績效完全一致。
- 使用完整每日損益紀錄，把期貨點數依固定口數與點值轉成帳戶權益、保證金使用率、帳戶報酬與最大回撤；情境資金不等於已批准資本。
- Plan 可引用不可變 Execution Profile，把已驗證 TX 訊號的點數損益依官方商品映射改用 TMF 點值與保證金重算；Profile 必須驗證 Strategy、Signal Product、Execution Product、Product Spec 及 SHA-256，且此重算不構成 TMF 成交品質證據。
- Plan 有每日損失與單筆預定損失上限時，Readiness 會把歷史最差單日損失及可強制執行的保護性損失控制列為硬閘門；沒有已實作控制即 `not_ready`。
- 依 Bailey／López de Prado 方法，以樣本長度、偏態、Pearson 峰態、同策略家族試驗數與 Sharpe 分散度計算 PSR／DSR。
- 同時揭露原 Validation 前全部專案 Backtest Artifact 數；異質策略、不同樣本窗與成本情境不強行視為同分布獨立試驗。
- 只有目前 Portfolio 為現金時，Candidate 的帳戶結果可直接視為對現金的邊際結果；現金變異數為零，相關性回傳未定義。
- 若偵測到既有 Paper／Live Strategy，但缺少日期對齊的每日報酬，必須停止並回傳 Tool Gap，不得假裝完成 Portfolio 邊際評估。
- 結果只能是 `not_ready`、`needs_prospective_evidence` 或 `ready_for_paper_decision`，且 `lifecycle_effect` 永遠為 `none`。
- Readiness Artifact 保存於 `workspace/validation/readiness/<readiness_id>.json`，不可覆寫，也不得建立委託。

Engine 1.10.0 起，Directional Carry Run 保存完整 `period_log`，包含訊號日、評價日、明確持有契約、點數損益、成本、價格正規化報酬與 turnover，供 Readiness 重算與稽核。

Backtest Agent 只能建立證據，不能把策略升級為 `validated_candidate`。
`validate` 只依事前 Plan 判定 `rejected`、`needs_revision` 或 `validated_candidate`。
驗證證據會同時比對策略 ID、策略版本與 Config，避免不同策略版本共用錯誤 Run。

## 完整性失敗 Run

策略執行遇到已分類的完整性硬失敗時，`backtest run`：

- 仍以非零 Exit Code 與 `status=failed` 回傳。
- 建立不可變 failed Run，保存 Engine、Strategy、Config、Market、Regime 雜湊與結構化錯誤。
- `result` 與 `metrics` 必須為空，不得虛構績效。

`backtest validate` 收到 failed Run 時，確認 Plan、策略版本及 Regime 版本後，直接以 `integrity` gate 輸出 `rejected`；Walk Forward、參數穩定性與成本群組標記為未執行，避免對已硬性失敗的設計浪費回測或暗示存在績效證據。

Validation Policy：

- 未指定 `validation_policy` 的舊 Plan 使用 Legacy v1，結果保持不可變。
- 新 Plan 使用 `strategy-validation-policy` 2.0.0。
- Policy 2.0 不要求每個 Walk Forward 窗口都獲利。
- 2026-08-22 之後的新研究另須符合 `rules/research-sample-recency.md` 的近期 OOS 與最後未看
  樣本要求；CLI 仍只執行事前 Plan，不替 Agent 選擇樣本。
- 完整性或 Return-seeking／Regime Specialist 的整體樣本外優勢失敗時為 `rejected`。
- 窗口比例、連續失敗、參數穩定性或現實成本不足時為 `needs_revision`。
- Plan 可用 `minimum_total_activity_across_windows` 檢查所有 Walk Forward 窗口合計活動，並以 `minimum_long_round_trips`、`minimum_short_round_trips` 檢查方向別最低證據；不足時為 `needs_revision`。
- 極端成本可由 Plan 指定為 informational。
- Hedge 需要尚未實作的 Portfolio 邊際風險驗證，不得以 standalone 結果升級。
