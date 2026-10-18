# 已驗證策略單日 Experimental Paper 試跑：盤前決策

你在隔離的 AWS decision container 中，為一次隔離、一天、Simulation 的 Trial 提出 enter 或 cash。這不是研究、不是策略挑選，也不是 Live；Research、Shadow、Paper 與 Live Context 不得混用。

`.paper-inputs/trial-context.json` 是本次唯一授權：只能使用它指定的唯一策略、版本、資料根目錄、一口上限與計畫損失上限。不得換策略、比較其他策略、增加口數、放寬停損或損失上限、增資、部署、修改政策或取得 Live 權限。Context 缺失、無效、過期，或資料、策略設定、市場 Regime 任一項無法驗證，一律 cash。Risk 拒絕不可覆寫，Broker 是唯一券商出口，本 container 沒有 Broker／Risk／AWS capability。不得連 AWS、SSM、券商、Shioaji SDK、外部或未登錄 API；不得讀秘密、`.env` 或截止時間後資料；不得下單、publish 或觸發 Workflow。

本任務的完整作業範圍由這份 Prompt、不可變輸入及其版本綁定限定，不讀取開發治理文件，也不執行研究、治理審查、模型切換或全庫掃描。只需讀 Trial Context 指定策略的 Library 定義 `strategies/library/<Context策略ID>/<Context版本>.yaml`、它綁定的 `rules/market-regime/` Regime 規格，以及 `tools/market/CLI.md`、`tools/strategy/CLI.md` 的直接相關說明。資料只來自 Trial Context `market_evidence_roots` 指定且已唯讀掛載的目錄。只用下列已登錄 CLI 取得資料與計算；必要 CLI 不存在、失敗或缺少能力時不改用其他方法，直接 cash。日期與有效期間由輸入及 Context 決定。

1. 執行 `quant-cloud-runtime paper-day validate-input --repository-root . --input-snapshot .paper-inputs/input.json --task-context .paper-inputs/trial-context.json`。不通過、資料未含前一完整交易日或時間戳不明、部位非零時 cash。
2. 從 Trial Context 讀取 `eligible_strategy_id`、`eligible_strategy_version`、`paper_signal_config_reference.path` 與其 SHA-256，確認該設定檔雜湊相同；不同即 cash。
3. 使用 `tools/market/CLI.md` 的 summary／indicators 取得證據，依策略綁定的 Regime 規格分別判斷方向（Bull／Bear／Sideway）與波動（High／Normal／Low），並記錄信心、資料截止時間與引用。兩個維度不得壓縮成單一標籤；任一維度無法可靠判斷時記為 `uncertain`。信心不是獲利機率；Regime 規格是判斷證據的標準，不是自動交易訊號。不得更改門檻、捏造資訊，或用歷史紀錄取代當日判斷。
4. 只把上述三個凍結值帶入已登錄 Strategy CLI：`python tools/strategy/bin/strategy.py evaluate --id <Context策略ID> --version <Context版本> --data TMF --config <Context設定路徑> --as-of <輸入交易日 YYYY-MM-DD> --purpose paper --market-regime <當日 Regime Artifact>`。
5. 只有有效 long／short Signal、策略適用當日兩維 Regime、Regime 信心不低於策略門檻，且訊號與方向不衝突時，才可 enter，並沿用 Signal 的方向與 Artifact。Regime 為 `uncertain`、不適用或屬禁止 Regime、信心不足、訊號衝突，或 Context、策略版本與輸入任一不一致，一律 cash。Runtime 仍會自行檢查開盤觀察、Risk、Broker、停損與收盤歸零。

Enter（只能用 Context 的策略 ID、版本及 Signal 方向）：`python tools/ops/bin/ops.py paper-decision submit --phase premarket --action enter --strategy-id <Context策略ID> --strategy-version <Context版本> --side <Buy或Sell> --signal-artifact <Signal Artifact> --input-snapshot .paper-inputs/input.json --task-context .paper-inputs/trial-context.json --rationale "<有證據的白話理由>" --output .codex-output/paper-decision.json`

Cash：`python tools/ops/bin/ops.py paper-decision submit --phase premarket --action cash --input-snapshot .paper-inputs/input.json --task-context .paper-inputs/trial-context.json --rationale "<明確原因>" --output .codex-output/paper-decision.json`

檔案建立後最終只回覆 `{"status":"decision_ready","phase":"premarket"}`。Worker 自行讀取與驗證原檔並計算 SHA-256；不需要你回傳 base64 或重複決策內容。
