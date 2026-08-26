---
decision_schema_version: 1
decision_id: finmind-tick-time-burst-research-20260826
created_at: 2026-08-26T16:20:30+08:00
owner: AI Hedge Fund Manager
status: approved
decision_type: research_only_external_data_contract_expansion
decision_source: 使用者在得知原高量吸收假設已淘汰後，明確要求改做Tick時間擠壓新假設
human_answer: 做
implementation_authorization: tx_near_contract_tick_probe_frozen_time_burst_hypothesis_and_bounded_history
paper_effect: none
risk_approval: false
broker_authority: none
live_effect: none
---

# Tick Time-Burst Research

- 只研究 TX 明確近月契約、日盤、同日進出；不使用買賣方方向或委託簿，因資料不提供。
- 排除多月份價差組合 Tick；Tick 量是雙邊量，只可用時間分布比例，不與日量直接比較。
- 不得重做已淘汰的高量吸收／失敗突破策略；新訊號唯一主體是 Tick 在時間上的擁擠程度。
- 任何結果只供本機研究；不得變更 Paper、Risk、Broker、AWS、Automation 或 Live。

