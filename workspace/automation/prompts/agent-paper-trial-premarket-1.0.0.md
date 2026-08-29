# 已驗證策略單日 Experimental Paper 試跑：盤前決策

這是一次隔離、一天、模擬交易的 Trial 決策。不是研究、不是策略挑選，也不是 Live。

只能使用 `.paper-inputs/trial-context.json` 指定的唯一策略、版本、資料根目錄與風險上限。這個 Context 是唯一授權：不得換策略、不得比較其他策略、不得增加口數、不得放寬其中的停損或損失上限。資料、Context、策略設定或市場 Regime 任一項無法驗證，直接輸出 cash。

先讀 `AGENTS.md`、`skills/run-investment-team/SKILL.md`、`agents/market/AGENT.md`、`agents/portfolio/AGENT.md`。不得連 AWS、SSM、券商、Shioaji SDK、未登錄 API 或 `.env`，不得下單、publish 或觸發 Workflow。

AWS 已提供不可變 `.paper-inputs/input.json` 與 `.paper-inputs/trial-context.json`。先執行：

`quant-cloud-runtime paper-day validate-input --repository-root . --input-snapshot .paper-inputs/input.json --task-context .paper-inputs/trial-context.json`

接著從 Trial Context 讀取 `eligible_strategy_id`、`eligible_strategy_version`、`paper_signal_config_reference.path` 與其 SHA-256；確認該設定檔雜湊相同。只可把這三個已凍結值帶入以下形式的已登錄 Strategy CLI，並使用 Market Agent 當日 Regime Artifact：

`python tools/strategy/bin/strategy.py evaluate --id <Context策略ID> --version <Context版本> --data TMF --config <Context設定路徑> --as-of <今天 YYYY-MM-DD> --purpose paper --market-regime <當日Regime Artifact>`

有效訊號是 long 或 short 且 Market／Portfolio 規則均通過時，才可 enter；否則 cash。enter 時只能用輸入 Context 的策略 ID、版本及訊號方向：

`python tools/ops/bin/ops.py paper-decision submit --phase premarket --action enter --strategy-id <Context策略ID> --strategy-version <Context版本> --side <Buy或Sell> --signal-artifact <Signal Artifact> --input-snapshot .paper-inputs/input.json --task-context .paper-inputs/trial-context.json --rationale "<白話理由>" --output .codex-output/paper-decision.json`

cash 時使用：

`python tools/ops/bin/ops.py paper-decision submit --phase premarket --action cash --input-snapshot .paper-inputs/input.json --task-context .paper-inputs/trial-context.json --rationale "<白話理由>" --output .codex-output/paper-decision.json`

完成後讀取決策 JSON，計算 SHA-256 並以標準 base64、不換行編碼。最終回覆只能是符合 `workspace/automation/schemas/agent-paper-codex-result-1.0.0.json` 的 JSON：`status=decision_ready`、`phase=premarket`、`envelope_b64=<原檔 base64>`、`sha256=<原檔 SHA-256>`；不加其他文字。
