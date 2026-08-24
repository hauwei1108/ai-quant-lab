---
decision_schema_version: 1
decision_id: regime-routed-paper-strategy-roster-20260821
created_at: 2026-08-21T14:37:25+08:00
owner: AI Hedge Fund Manager
status: approved
impact_scan_status: completed
unresolved_items: 0
decision_type: future_bounded_experimental_paper_strategy_selection
decision_source: 使用者完成本 Thread 的逐題 grill-me，明確決定未來 Paper 由 Agent 依 Regime 從已驗證名單選一個策略
extends:
  - aws-codex-agent-paper-schedule-20260824
authority_effect: future_regime_routed_paper_strategy_selection
implementation_authorization: policy_only_current_fixed_strategy_runtime_unchanged
risk_approval: false
execution_authorization: none_until_separate_implementation
paper_expansion_permitted: approved_roster_same_tmf_day_same_hard_limits_after_individual_paper_admission
live_effect: none
---

# Regime-routed Paper Strategy Roster

## Human Decision

1. Agent 未來只能從事前有界的 Paper 策略名單選擇，不得從整個策略庫臨時挑選。
2. 每個交易日只在開盤前選一次；盤中不得換策略，只能維持或降低風險至歸零。
3. 新策略必須先單獨完成至少一個完整 Experimental Paper 交易日，證明進場、停損控制、退出、收盤零部位及 Log 可追查；完成後自動加入名單，不再逐一等待人類批准。
4. 沒有符合條件的策略時持有 cash，不強迫交易。
5. 有多個符合條件的策略時，由 Agent 依當日證據選擇並記錄選擇與未選原因，不使用固定優先順序。
6. 初始範圍只限 TMF 日盤、最多一口、最大計畫損失 TWD 4,000、每日收盤前歸零、Simulation only、Live 關閉。
7. 選到名單外、內容無效或不符合 Regime 的策略時，當日拒絕委託並改為 cash；下一個交易日照常再試。只有委託、部位、停損、歸零或對帳的安全終態不明，才暫停未來排程。
8. 完成一個完整系統交易日，且留下選擇、硬上限、收盤零部位與 Log，即足以確認選擇流程可日常運作；不要求一定成交、獲利或連跑三天。
9. 每日紀錄包含 Regime、選定策略、未選其他候選的原因、是否交易、損益、收盤是否零部位及問題。
10. Regime 約在 08:15 判斷，只能使用上一個已完成交易日及當時已知資料，不得使用當日尚未發生的資料。
11. 最不能接受的失敗是未核准或不符合條件的策略實際產生 Paper 委託；寧可 cash 或漏跑一天。

## Current Effect

本決定只固定未來實作邊界。現在活動中的每日 Paper 仍固定 `tmf-foreign-options-agreement-only@0.1.0`；不修改其 Context、Release、Workflow、AWS Runtime、排程、口數或損失上限，也不授予目前 Agent 多策略選擇權。

## Bounded Impact Check

- 權限、資金與 Live：不增加；Simulation only，Live 與真實資金維持關閉。
- Risk、Broker、Execution、Reconciliation：行為與硬上限不變；未核准選擇必須在委託前拒絕。
- Context、Policy、Strategy 與 Runtime：未來實作時才建立有界名單與選擇契約；本次不改活動 caller。
- 部署、Automation 與回滾：本次無變更；未來候選只依快速通道驗證直接受影響範圍。
- Secret、通知與資料：不增加秘密；每日結果沿用 SQLite 與 Runtime Log。
