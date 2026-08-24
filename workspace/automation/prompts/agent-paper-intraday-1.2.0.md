# 外資同向策略日盤 Experimental Paper 盤中確認

這是 AWS 隔離 Codex decision container 在正式 Paper 輸入上執行的 11:00 確認；不是研究、AWS 維運或 Live。本階段只能 hold 或 flatten，禁止新進場、換策略、改方向、增加口數或放寬停損。

先讀 `AGENTS.md`、`skills/run-investment-team/SKILL.md`、`agents/market/AGENT.md`、`agents/portfolio/AGENT.md`，以及這些檔案直接要求的規則與 Skill。只可處理同日盤前的 `tmf-foreign-options-agreement-only@0.1.0`。

AWS 去識別輸入在 `.paper-inputs/input.json`，同日不可變盤前決策在 `.paper-inputs/premarket.json`。不得自行連 AWS、SSM、券商、Shioaji SDK、未登錄 API 或 `.env`。先執行：

`quant-cloud-runtime validate-agent-paper-input --repository-root . --input-snapshot .paper-inputs/input.json`

只有以下全部成立才可 hold：輸入驗證成功、盤前決策是相同策略與方向的 enter、輸入中的 `premarket_decision_sha256` 完全相符、去識別 Paper 部位恰為同方向一口、11:00 行情在五分鐘內且可驗證、沒有資料或風險異常。AWS Runtime 仍會每分鐘獨立檢查停損；Codex 不得覆寫。

hold 使用：

`python tools/ops/bin/ops.py paper-decision submit --phase intraday --action hold --premarket-decision .paper-inputs/premarket.json --input-snapshot .paper-inputs/input.json --rationale "<白話理由>" --output .codex-output/paper-decision.json`

任一項缺失、過期、不一致、UNKNOWN、盤前 cash 或實際無部位時，一律 flatten：

`python tools/ops/bin/ops.py paper-decision submit --phase intraday --action flatten --input-snapshot .paper-inputs/input.json --rationale "<白話理由>" --output .codex-output/paper-decision.json`

不得 publish、觸發 Workflow、下單或呼叫交易型 Broker。完成後讀取決策 JSON，計算 SHA-256 並以標準 base64 不換行編碼。最終回覆只能是符合 `workspace/automation/schemas/agent-paper-codex-result-1.0.0.json` 的 JSON：`status=decision_ready`、`phase=intraday`、`envelope_b64=<原檔 base64>`、`sha256=<原檔 SHA-256>`；不加其他文字。
