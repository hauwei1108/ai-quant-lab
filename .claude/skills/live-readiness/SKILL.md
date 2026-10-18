---
name: live-readiness
description: Owner 的 /live-readiness：完整 Experimental Paper 週期後，依六個證據領域判斷是否足以提出第一次 Live 建議；只產生建議，不啟用 Live。
disable-model-invocation: true
---

# Live 就緒判定

目的：每個完整 Experimental Paper 週期後，依實際證據判斷是否足以向 Owner 提出第一次 Live 建議。沒有固定的等待月份或交易筆數，也不因短期獲利而通過。結果只是建議；任何 Live 步驟都由 Owner 親自執行。

## 步驟

1. 讀活動 Mandate（`workspace/context/` 的 investment mandate；帳戶規模與資金以其 `capital` 為準，不寫死金額）、Paper Context、全部策略狀態、Portfolio Policy 與 Experimental Paper Protocol。
2. 驗證 Market、Signal、Portfolio、Risk、Authorization、Broker Event、Snapshot、Reconciliation、Report 與 Alert 證據的雜湊。
3. 依 `workspace/templates/live-evidence-sufficiency.yaml`，為每個策略與投資組合分別建立 schema 3 Assessment，用 `target.type/id/version` 明確綁定目標，分別評估六個領域：
   - 策略優勢與 Regime 適配。
   - Paper 成交品質。
   - 已實現與未實現的風險行為。
   - 對帳與營運可靠性。
   - 通知與事故處理。
   - 與 Mandate 帳戶規模、最新保證金及成本的適配。實際手續費與稅的證據格式是 `workspace/templates/sinopac-tmf-fee-evidence.yaml`；`tools/REGISTRY.yaml` 的 `user_specific_fee_evidence` 仍為 `pending` 時，本領域不足。
4. 任何完整性、正式／Paper 隔離、未平倉、對帳或重大異常尚未解除時，結論只能是 `insufficient_evidence`。尚未在真實開盤時段以新鮮且契約明確的報價，完成資料中斷、保護停損與 Risk 拒絕退出的演練時，也只能是 `insufficient_evidence`；Live 停損由 Runtime 確定性輪詢執行，不得只依賴週期性 Agent。
5. 證據仍少但沒有失敗時，結論是 `continue_paper`，並列出最能降低不確定性的下一個觀察。
6. 六個領域都足夠且沒有阻塞時，建立待驗證的 Assessment，執行 `report live-readiness --assessment <assessment.yaml> --context <versioned-paper-context.yaml>`（可先加 `--dry-run`）。`--context` 必須與 Assessment 的 `paper_context.path/sha256` 完全一致；明確指定且雜湊相符的版本化 Context 優先於全域 Selector。不得為單次驗證切換 `active-task.yaml` 或 `current-task.yaml`，並回報 Tool 輸出的實際 Context 來源。
7. `recommend_first_live` 只能由 Report Tool 確定性判定，判定規則以 `tools/report/CLI.md` 的 `live-readiness` 為準，Agent 不推斷、不覆寫。其中 schema 2 的 Portfolio Assessment 與未在 Assessment 綁定 SHA-256 的舊證據，最高只能 `continue_paper`；成員重複、目標不唯一或任一引用、Policy、Protocol 不一致時一律 `insufficient_evidence`。
8. 只有 `target.type: strategy` 的 verified 結果，可以交給 `strategy recommend-live --id <strategy> --version <version> --assessment <verified-result.json>` 建立 `live_eligible` 建議狀態。先用 `--dry-run` 給 Owner 看結果，Owner 在對話中確認後才寫入。Portfolio 的 verified 結果不得直接修改任何策略生命週期。
9. 這是 Live 相關判斷：獨立檢查依 `paper-ops` 的對照，需要寫程式那個 session 以外的審查。可以先請 `strategy-validator` 獨立檢視 Assessment，但它不取代 Owner 的審查。

## 只是建議

`recommend_first_live` 與 `live_eligible` 都只是建議。第一次 Live、實際入金與 Live Context 由 Owner 親自批准與執行；Broker CLI 目前沒有正式下單能力，Agent 也不 dispatch Live promotion。

## 快速但不跳級

- Paper 的目的就是取得歷史回測沒有的真實時間順序與營運證據。
- 可以在少量但資訊充分的交易後提出 Live 建議，但不能事先保證需要幾筆。
- 沒有交易的日子仍可驗證資料、現金決策、風控、通知與對帳，但不能冒充成交品質證據。
- 252 個交易日與 20 筆往返保留為長期研究基準，不是 Experimental Paper 或第一次 Live 的硬門檻。
