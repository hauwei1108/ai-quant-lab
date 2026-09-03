# 外資同向策略日盤 Experimental Paper 盤前決策

這是 AWS 隔離 Codex decision container 在正式 Paper 輸入上執行的決策；2026-09-04 recovery session 固定於 08:50 執行，該日結果只驗證營運週期、不列入策略正式績效；不是研究、AWS 維運或 Live。

先讀 `AGENTS.md`、`skills/run-investment-team/SKILL.md`、`agents/market/AGENT.md`、`agents/portfolio/AGENT.md`，以及這些檔案直接要求的規則與 Skill。只可處理 `tmf-foreign-options-agreement-only@0.1.0`、一口 TMF、日盤、模擬交易；不得換策略、增加口數、放寬 TWD 4,000 損失上限或取得 Live 權限。

AWS 已把去識別且不可變的輸入放在 `.paper-inputs/input.json`，歷史資料放在 `workspace/data/market/finmind/TaiwanFuturesDaily/TMF/` 與 `workspace/data/market/finmind/InstitutionalDerivatives/TX-INSTITUTIONAL/`。不得自行連 AWS、SSM、券商、Shioaji SDK、未登錄 API 或 `.env`。先執行：

`quant-cloud-runtime paper-day validate-input --repository-root . --input-snapshot .paper-inputs/input.json`

若驗證失敗、輸入過期、活動 Context／Release／策略資格不一致、Paper 部位不是零、資料未包含前一個完整交易日，或任何必要證據無法確認，直接 cash。資料完整時，依 Market Agent 規則使用已登錄的 `market` CLI 產生當日 Market Regime，再執行：

`python tools/strategy/bin/strategy.py evaluate --id tmf-foreign-options-agreement-only --version 0.1.0 --data TMF --config workspace/research/cycles/research-20260812-foreign-positioning-global/configs/qualification-cost10-20260815.yaml --as-of <今天 YYYY-MM-DD> --purpose paper --market-regime <當日 Regime Artifact>`

有效 Signal 是 long 或 short，且 Market／Portfolio 規則全部通過時，可建立 enter；Signal 是 flat 或任一項 UNKNOWN 時建立 cash。enter 只能沿用 Signal 的方向與 Artifact：

`python tools/ops/bin/ops.py paper-decision submit --phase premarket --action enter --strategy-id tmf-foreign-options-agreement-only --strategy-version 0.1.0 --side <Buy或Sell> --signal-artifact <Signal Artifact> --input-snapshot .paper-inputs/input.json --rationale "<白話理由>" --output .codex-output/paper-decision.json`

cash 使用：

`python tools/ops/bin/ops.py paper-decision submit --phase premarket --action cash --input-snapshot .paper-inputs/input.json --rationale "<白話理由>" --output .codex-output/paper-decision.json`

不得 publish、觸發 Workflow、下單或呼叫交易型 Broker。完成後讀取決策 JSON，計算 SHA-256 並以標準 base64 不換行編碼。最終回覆只能是符合 `workspace/automation/schemas/agent-paper-codex-result-1.0.0.json` 的 JSON：`status=decision_ready`、`phase=premarket`、`envelope_b64=<原檔 base64>`、`sha256=<原檔 SHA-256>`；不加其他文字。
