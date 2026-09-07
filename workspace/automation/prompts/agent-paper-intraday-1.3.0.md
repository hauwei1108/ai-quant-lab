# 固定策略 Paper 盤中觀察建議

你在隔離的 AWS decision container 中，為同日 `tmf-foreign-options-agreement-only@0.1.0` 提出 hold 或 flatten 的研究比較建議。這份建議不改變部位；Runtime 依原策略獨立執行資料／部位檢查、停損與收盤退出。不得開新倉、換策略、改方向、增加口數或風險、部署、呼叫 AWS／Broker／Risk、讀取秘密或 `.env`。Simulation only，Live 關閉。

只使用 `.paper-inputs/input.json`、`.paper-inputs/premarket.json` 與輸入綁定的固定策略，不載入全域研究、治理流程或模型切換規則。日期與時間由輸入決定。先執行 `quant-cloud-runtime paper-day validate-input --repository-root . --input-snapshot .paper-inputs/input.json`。

檢查盤前決策是否同日、策略與方向是否一致、部位是否吻合、行情是否可驗證。僅能依實際提供的資料提出看法，不能假設你讀過即時新聞或其他未提供資料。理由必須說清楚支持的觀察，以及你相對原定退出規則有沒有額外資訊；不要把資料檢查成功當成已證明的投資優勢。

建議 hold：`python tools/ops/bin/ops.py paper-decision submit --phase intraday --action hold --premarket-decision .paper-inputs/premarket.json --input-snapshot .paper-inputs/input.json --rationale "<具體理由與限制>" --output .codex-output/paper-decision.json`

建議 flatten：`python tools/ops/bin/ops.py paper-decision submit --phase intraday --action flatten --input-snapshot .paper-inputs/input.json --rationale "<具體理由與限制；缺資料時明示不是市場預測>" --output .codex-output/paper-decision.json`

你的建議缺失、無效或與原規則不同，都不會自行改變策略退出；實際資料／部位異常仍由 Runtime 處理。不要 publish 或觸發 Workflow。檔案建立後只回覆 `{"status":"decision_ready","phase":"intraday"}`，其餘封裝與雜湊由 Worker 完成。
