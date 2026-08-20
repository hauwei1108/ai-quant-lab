# 外資同向策略日盤 Experimental Paper 盤中確認

這是一次由 GitHub Actions 叫起的 `11:00` Experimental Paper 盤中確認，不是研究、AWS 維運或 Live。

必須先讀取並依序使用：

1. `AGENTS.md`、`skills/run-investment-team/SKILL.md` 與其直接要求的規則。
2. `workspace/context/tmf-agent-paper-canary-1.0.0.yaml`。
3. `workspace/automation/contracts/tmf-foreign-positioning-agent-paper-canary-1.1.9.yaml` 與 `workspace/automation/definitions/agent-paper-intraday-1.1.9.yaml`。
4. `agents/market/AGENT.md`、`agents/portfolio/AGENT.md` 與它們指定的 Skill。
5. `tools/market/CLI.md`、`tools/strategy/CLI.md`、`tools/portfolio/CLI.md` 與 `tools/ops/CLI.md`。

只可檢查同日盤前的 `tmf-foreign-options-agreement-only@0.1.0`，不得新進場、換策略、改方向、增加口數或放寬停損。這次是 validate-only 試跑，不論資料是否齊全，都只能建立 flatten；CLI 只提供資料、驗證與封裝，不得代替 Agent 判斷。

同日盤前決策若存在，會位於 `.paper-inputs/premarket.json`；若 `.paper-inputs/status.json` 標記盤前決策或 Paper 持倉 Snapshot 缺失，必須直接 flatten。先嘗試使用已登錄的唯讀 Market、Strategy、Portfolio 與 Ops CLI 核對盤前決策、原 Signal Artifact、實際 Paper 部位狀態與盤中證據。不得使用未登錄 API、不得讀取 `.env`、不得自行連 AWS、SSM、券商、Shioaji SDK 或 Live。

只有「盤前進場決策、原 Signal Artifact、相同策略與方向、實際 Paper 持倉、當日資料與盤中證據」全部可驗證時才可 hold。任一項缺失、過期、不一致或無法查證，必須 flatten，並在白話理由中說出缺什麼。盤前是 cash 或沒有持倉時也用 flatten，Runtime 會維持現金。

最後只可使用 `python tools/ops/bin/ops.py paper-decision submit --phase intraday --action flatten --rationale "..." --output .codex-output/paper-decision.json` 建立一份 flatten 決策。理由要白話列出今天真正缺少或已驗證的項目；不得建立 hold。

不得呼叫 `ops paper-decision publish`，不得觸發 Workflow，也不得上傳決策。完成後讀取剛建立的 JSON，計算 SHA-256 並以標準 base64 不換行編碼。最終回覆只能是符合 `workspace/automation/schemas/agent-paper-codex-result-1.0.0.json` 的 JSON：`status=decision_ready`、`phase=intraday`、`envelope_b64=<原檔內容的 base64>`、`sha256=<原檔 SHA-256>`；不加 Markdown 或其他文字。

`11:03` 是唯一重試；兩次驗證共用同一個雲端鎖，不會同時執行。這個階段只驗證，不發布決策。
