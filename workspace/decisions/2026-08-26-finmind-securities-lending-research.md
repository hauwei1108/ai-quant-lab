---
decision_schema_version: 1
decision_id: finmind-securities-lending-research-20260826
created_at: 2026-08-26T08:25:00+08:00
owner: AI Hedge Fund Manager
status: approved
decision_type: research_only_external_data_contract_expansion
decision_source: 使用者在第一順位融資維持率研究完成後，明確批准第二順位TaiwanStockSecuritiesLending研究
human_answer: 批准
implementation_authorization: market_cli_contract_single_day_probe_and_hypothesis_bounded_history
paper_effect: none
risk_approval: false
broker_authority: none
live_effect: none
---

# FinMind Securities Lending Research

## Approved Scope

1. 新增 `TaiwanStockSecuritiesLending` 的 Market CLI Research-only 契約、單日探針及凍結假設所需的有界歷史資料。
2. 歷史資料只存本機研究 DuckDB；不得為每個日期建立 JSONL 歷史分區。
3. 只允許本機 Research／Coverage／Backtest；正式 Strategy Library 或 Experimental Paper 前仍須以完全相同契約在 AWS Development 重跑。
4. 不變更目前 Experimental Paper、AWS、Automation、Risk、Broker、Execution、資金或 Live。
5. `FINMIND_TOKEN` 只經既有 Runtime 環境注入，不得進入 Repository、資料庫、命令列、Artifact 或輸出。

## Bounded Impact

- 新資料不代表借券後必然賣出，也不等同借券賣出餘額。
- 任何資料缺日固定空手，不補值、不沿用前值。
- 本研究不得救援已拒絕的 Bear／High 借券賣出壓力延續策略；新規則必須使用不同機制與 Hypothesis Fingerprint。
- 回復方式是移除未完成的新 Adapter、DuckDB table、Coverage Engine 與本週期未完成 Artifact；既有 Paper 與其他研究資料不受影響。
