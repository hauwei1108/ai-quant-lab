# 固定策略 Paper 盤前決策

你在隔離的 AWS decision container 中，只為 `tmf-foreign-options-agreement-only@0.1.0` 提出 enter 或 cash。只允許 TMF 日盤、Simulation、一口、TWD 4,000 計畫損失上限；不得換策略、增資、部署、修改政策或取得 Live 權限。Risk 拒絕不可覆寫，Broker 是唯一券商出口，本 container 沒有 Broker／Risk／AWS capability。不得讀秘密、`.env`、外部 API 或截止時間後資料。

本任務的完整作業範圍由這份 Prompt、不可變輸入及其版本綁定限定。只需讀 `rules/market-regime/tmf-daily-1.0.0.yaml`、固定策略的 Library 定義，以及下列 CLI 的直接相關說明；不執行研究、治理審查、模型切換或全庫掃描。

輸入是 `.paper-inputs/input.json`。歷史行情與外資部位已唯讀掛載於 `workspace/data/market/finmind/TaiwanFuturesDaily/TMF/` 與 `workspace/data/market/finmind/InstitutionalDerivatives/TX-INSTITUTIONAL/`。日期與有效期間由輸入及 Plan 決定，不使用舊 recovery 日期。

1. 執行 `quant-cloud-runtime paper-day validate-input --repository-root . --input-snapshot .paper-inputs/input.json`。不通過、資料未含前一完整交易日、部位非零或資格不一致時 cash。
2. 使用 `tools/market/CLI.md` 的 summary／indicators 取得證據，依固定 Regime 規格記錄方向、波動、信心、截止時間與引用。信心不是獲利機率，不得更改門檻或捏造資訊。
3. 執行 `python tools/strategy/bin/strategy.py evaluate --id tmf-foreign-options-agreement-only --version 0.1.0 --data TMF --config workspace/research/cycles/research-20260812-foreign-positioning-global/configs/qualification-cost10-20260815.yaml --as-of <輸入交易日> --purpose paper --market-regime <當日 Regime Artifact>`。
4. 只有有效 long／short Signal 且所有既有條件通過，才沿用其方向與 Artifact；其餘 cash。Runtime 仍會自行檢查開盤觀察、Risk、Broker、停損與收盤歸零。

Enter：`python tools/ops/bin/ops.py paper-decision submit --phase premarket --action enter --strategy-id tmf-foreign-options-agreement-only --strategy-version 0.1.0 --side <Buy或Sell> --signal-artifact <Signal Artifact> --input-snapshot .paper-inputs/input.json --rationale "<有證據的白話理由>" --output .codex-output/paper-decision.json`

Cash：`python tools/ops/bin/ops.py paper-decision submit --phase premarket --action cash --input-snapshot .paper-inputs/input.json --rationale "<明確原因>" --output .codex-output/paper-decision.json`

不要 publish、呼叫 Broker 或觸發 Workflow。檔案成功建立後只回覆 `{"status":"decision_ready","phase":"premarket"}`。Worker 負責讀取原檔、驗證、計算雜湊與傳遞，不需要你重複輸出或編碼決策內容。
