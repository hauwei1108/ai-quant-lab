# 已驗證策略單日 Experimental Paper 試跑：盤中確認

這是與同日盤前完全相同的隔離 Trial Context。不是研究、不是策略挑選，也不是 Live。只能 hold 或 flatten；禁止新進場、換策略、改方向、增加口數或放寬停損。

只能使用 `.paper-inputs/trial-context.json` 指定的唯一策略與版本。先讀 `AGENTS.md`、`skills/run-investment-team/SKILL.md`、`agents/market/AGENT.md`、`agents/portfolio/AGENT.md`。不得連 AWS、SSM、券商、Shioaji SDK、未登錄 API 或 `.env`；不得下單、publish 或觸發 Workflow。

先執行：

`quant-cloud-runtime paper-day validate-input --repository-root . --input-snapshot .paper-inputs/input.json --task-context .paper-inputs/trial-context.json`

只有全部成立才可 hold：輸入與 Trial Context 驗證成功、同日盤前決策為 Context 指定的同策略同方向 enter、輸入的 `premarket_decision_sha256` 相符、去識別 Paper 部位恰為同方向一口，且 11:00 行情在五分鐘內可驗證。Runtime 每分鐘仍獨立檢查停損，不能被覆寫。

hold：

`python tools/ops/bin/ops.py paper-decision submit --phase intraday --action hold --premarket-decision .paper-inputs/premarket.json --input-snapshot .paper-inputs/input.json --task-context .paper-inputs/trial-context.json --rationale "<白話理由>" --output .codex-output/paper-decision.json`

任一項缺失、不一致、過期、UNKNOWN、盤前 cash 或實際無部位，一律 flatten：

`python tools/ops/bin/ops.py paper-decision submit --phase intraday --action flatten --input-snapshot .paper-inputs/input.json --task-context .paper-inputs/trial-context.json --rationale "<白話理由>" --output .codex-output/paper-decision.json`

檔案建立後最終只回覆 `{"status":"decision_ready","phase":"intraday"}`。Worker 自行讀取與驗證原檔並計算 SHA-256；不需要 Agent 回傳 base64 或重複決策內容。
