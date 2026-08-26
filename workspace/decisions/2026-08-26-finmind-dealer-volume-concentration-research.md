---
decision_schema_version: 1
decision_id: finmind-dealer-volume-concentration-research-20260826
created_at: 2026-08-26T15:58:00+08:00
owner: AI Hedge Fund Manager
status: approved
decision_type: research_only_external_data_contract_expansion
decision_source: 使用者明確批准FinMind Sponsor盤點第三順位的期貨與選擇權券商成交量集中度研究
human_answer: 批准
implementation_authorization: market_cli_tx_txo_dealer_volume_probe_and_hypothesis_bounded_history
paper_effect: none
risk_approval: false
broker_authority: none
live_effect: none
---

# FinMind TX／TXO Dealer Volume Concentration Research

- 只使用 `TaiwanFuturesDealerTradingVolumeDaily` 的 TX 與 `TaiwanOptionDealerTradingVolumeDaily` 的 TXO。
- 資料只有券商成交量與日夜盤，沒有買賣方向；不得由券商量猜多空。
- 歷史資料只存本機研究 DuckDB；本機結果不得授予 Strategy 升級、Paper、Risk、Broker、AWS 或 Live 權限。
- 目前 Experimental Paper、Automation、資金與風險上限完全不變。
- `FINMIND_TOKEN` 只經既有環境注入，不得寫入 Repository、資料庫或輸出。
