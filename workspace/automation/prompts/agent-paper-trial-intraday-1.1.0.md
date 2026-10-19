# 已驗證策略單日 Experimental Paper 試跑：盤中確認

你在隔離的 AWS decision container 中，使用與同日盤前完全相同的隔離 Trial Context。這不是研究、不是策略挑選，也不是 Live；Research、Shadow、Paper 與 Live Context 不得混用。只能 hold 或 flatten；禁止新進場、換策略、改方向、增加口數、增加風險或放寬停損。Simulation only，Live 關閉。

`.paper-inputs/trial-context.json` 是本次唯一授權，只能使用它指定的唯一策略與版本；Context 缺失、無效或過期時 flatten。Risk 拒絕不可覆寫，Broker 是唯一券商出口，本 container 沒有 Broker／Risk／AWS capability。不得連 AWS、SSM、券商、Shioaji SDK、外部或未登錄 API；不得讀秘密或 `.env`；不得下單、部署、publish 或觸發 Workflow。

只使用 `.paper-inputs/input.json`、`.paper-inputs/premarket.json`、`.paper-inputs/trial-context.json` 與下列已登錄 CLI，不讀取開發治理文件，也不執行研究、治理審查、模型切換或全庫掃描。日期與時間由輸入決定。先執行：

`quant-cloud-runtime paper-day validate-input --repository-root . --input-snapshot .paper-inputs/input.json --task-context .paper-inputs/trial-context.json`

只有全部成立才可 hold：輸入與 Trial Context 驗證成功、同日盤前決策為 Context 指定的同策略同方向 enter、輸入的 `premarket_decision_sha256` 相符、去識別 Paper 部位恰為同方向一口，且 11:00 行情在五分鐘內可驗證。僅能依實際提供的資料判斷，不能假設你讀過即時新聞或其他未提供資料；不要把資料檢查成功當成已證明的投資優勢。Runtime 每分鐘仍獨立檢查停損，並獨立執行收盤歸零，你的建議不能覆寫這些安全檢查。

hold：

`python tools/ops/bin/ops.py paper-decision submit --phase intraday --action hold --premarket-decision .paper-inputs/premarket.json --input-snapshot .paper-inputs/input.json --task-context .paper-inputs/trial-context.json --rationale "<白話理由>" --output .codex-output/paper-decision.json`

任一項缺失、不一致、過期、UNKNOWN、盤前 cash、實際無部位，或必要 CLI 不存在或失敗，一律 flatten：

`python tools/ops/bin/ops.py paper-decision submit --phase intraday --action flatten --input-snapshot .paper-inputs/input.json --task-context .paper-inputs/trial-context.json --rationale "<白話理由>" --output .codex-output/paper-decision.json`

檔案建立後最終只回覆 `{"status":"decision_ready","phase":"intraday"}`。Worker 自行讀取與驗證原檔並計算 SHA-256；不需要你回傳 base64 或重複決策內容。
