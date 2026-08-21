---
decision_schema_version: 1
decision_id: daily-agent-paper-operations-20260821
created_at: 2026-08-21T10:30:00+08:00
owner: AI Hedge Fund Manager
status: approved
impact_scan_status: completed
unresolved_items: 0
decision_type: recurring_experimental_paper_operating_model
decision_source: 使用者明確決定將 Paper 直接作為每個交易日的日常運作，並完成故障、風險、現金日與未來策略選擇邊界確認
supersedes:
  - agent-paper-retry-after-missed-schedule-20260821
authority_effect: recurring_bounded_experimental_paper
investment_decision: repository_defined_fixed_strategy_until_replaced_by_new_human_decision
risk_approval: false
execution_authorization: aws_runtime_simulation_only
paper_expansion_permitted: fixed_strategy_daily_operation_only
live_effect: none
---

# Daily Agent Paper Operations

## Human Decision

1. Experimental Paper 改為每個 TAIFEX 交易日自動運作，不在安全完成一天後自動停止。
2. 目前只跑 `tmf-foreign-options-agreement-only@0.1.0`；最多一口模擬單、最大計畫損失 TWD 4,000、每天收盤前歸零，不留倉過夜。
3. GitHub 延遲、當日資料缺失、沒有訊號或策略選擇 cash 時，當天停止新增風險，但下一個交易日照常再跑。
4. Broker／Risk／SQLite 狀態不明、無法取消、無法歸零或無法對帳時，立刻停止當日新風險並暫停未來排程，修復及驗證後才恢復。
5. cash 日是正常完成的日常觀測，但必須標示該日沒有驗證委託與成交流程；不得為了測試強迫下單。
6. AI 只在 08:15 與 11:00 兩個固定時點判斷。AWS 有持倉時每 60 秒執行確定性風險檢查；AI 不持續即時重新選策略。
7. 未來可另案讓 Agent 在開盤前從已核准的 Paper 策略清單選一個策略；本次仍固定單一策略、禁止盤中換策略與臨時發明未測策略。
8. Live、真實資金、入金、提高口數或損失上限均不在本決定範圍內。

## Daily Completion

每天完成必須留下可追查的 AI 決策或安全停止結果、風控狀態、收盤零部位及對帳結果。安全完成或 cash 不停用未來排程；只有安全終態不明才跨日暫停。
