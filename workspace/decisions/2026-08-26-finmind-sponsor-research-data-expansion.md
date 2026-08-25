---
decision_schema_version: 1
decision_id: finmind-sponsor-research-data-expansion-20260826
created_at: 2026-08-26T00:08:00+08:00
owner: AI Hedge Fund Manager
status: approved
decision_type: research_only_external_data_contract_expansion
decision_source: 使用者表示應儘量榨乾FinMind Sponsor價值，並在「選擇性盤點與探測」和「全部下載」間選擇A
human_answer: A
implementation_authorization: selective_market_cli_contract_and_single_day_read_only_probe
paper_effect: none
risk_approval: false
broker_authority: none
live_effect: none
---

# FinMind Sponsor Research Data Expansion

## Human Decision

1. 不把所有 Sponsor 資料無差別下載；先依歷史長度、時間安全、研究獨特性、API／儲存成本與既有家族去重排序。
2. 第一順位為 `TaiwanStockMarginMaintenance`，第二順位為 `TaiwanStockSecuritiesLending`。
3. 本次只批准第一順位的 Market CLI Research-only 契約與單一完整日期小範圍探測；擴大量下載前仍須先證明欄位、日期、Universe 與不可偷看未來的契約成立。
4. 任何新資料只供本機 Research／Backtest；不得授予 Strategy、Paper、Risk、Broker、AWS、Automation、部署或 Live 權限。
5. `FINMIND_TOKEN` 仍只由既有環境注入，不得寫入 Repository、資料庫、Artifact 或輸出。

## Fact And Tradeoff

- FinMind 官方文件列出 75+ 台灣市場資料集；Sponsor 的價值主要在全市場單日請求、Sponsor-only 籌碼資料及長歷史，不等於所有資料都適合回測。
- `TaiwanStockMarginMaintenance` 官方標示 2001-01-05 起、週一至六約22:30更新，可單日取得全市場；但只涵蓋有融資餘額且當日有交易的上市／上櫃標的，Universe 不是全體股票。
- `TaiwanStockSecuritiesLending` 官方標示 2001-05-01 起、平日約15:00更新，與已測過的信用交易借券餘額不同，屬成交流量資料。
- 月營收舊歷史沒有可信逐筆公告時間，不因可下載而解除既有 lookahead 拒絕。
- 全量 Tick 資料歷史長但下載、儲存與清理成本高，且 Sponsor 非 SponsorPro 無全市場單日 parquet 快速路徑，不列本次第一順位。

## Bounded Impact Check

- 權限、資金與 Live：不增加；Live、真實資金與入金維持關閉。
- Risk、Broker、Execution、Reconciliation：完全不變，無交易型 caller。
- Context、Strategy 與 Paper：目前固定 `tmf-foreign-options-agreement-only@0.1.0` Paper 不變；新資料不得被活動 Paper 讀取。
- CLI／資料：只新增 Market CLI 的一個 FinMind Research-only Adapter、不可變單日 Artifact與狹窄測試；不得直接呼叫第三方 SDK 或建立第二個 Token 管道。
- AWS／Automation／部署：無變更；本機結果不得作 Qualification Evidence。
- Rollback：刪除未完成的本次單日 probe Artifact，移除新 CLI capability、Registry與測試；既有 FinMind／Paper資料不受影響。
- Secret／通知：不新增秘密、不輸出帳戶識別、不發外部通知。
