---
decision_schema_version: 1
decision_id: resume-fixed-paper-after-planned-pause-20260901
created_at: 2026-09-01T09:00:00+08:00
owner: AI Hedge Fund Manager
status: approved
decision_source: 使用者在私人 Owner Thread 明確要求重啟固定策略 Paper，並要求計畫性關閉或部署完成後必須同任務恢復
decision_type: recurring_experimental_paper_resume_and_maintenance_restore_contract
authority_effect: restore_existing_fixed_daily_simulation_only_paper
investment_decision: tmf-foreign-options-agreement-only@0.1.0_or_cash
risk_approval: existing_one_contract_twd_4000_only
execution_authorization: simulation_only_after_zero_position_release_and_rehearsal
paper_expansion_permitted: false
live_effect: none
---

# Resume fixed Paper and restore after planned pauses

## Human decision

Owner 要求恢復既有 `tmf-foreign-options-agreement-only@0.1.0` 日常 Experimental Paper，並把下列要求升格為 Repository 鐵律：Paper 若只是因部署、切版、Context 更換、計畫性維護或驗證而暫停，原工作必須在成功或回滾後同任務恢復並驗證四個 timers；不得把原本已啟用的 Paper 遺留為關閉狀態。

恢復仍限 TMF 日盤、Simulation only、最多一口、最大計畫損失 TWD 4,000、固定單一策略或 cash、盤中不得換策略、每日歸零與外部對帳。Live、真實資金、新商品、新 Session、提高硬上限、Risk／Broker 覆寫與新策略均不在本決定範圍。

## Safety boundary

計畫性恢復不能覆寫真正的安全暫停。Broker、Risk、委託、部位、歸零或對帳任一終態不明時，先保持 timers 關閉並完成 Snapshot、Reconciliation 與 Recovery Gate；只有明確驗證 Simulation 零部位、活動 Context、exact image、固定策略、核心安全測試與同 Runtime 無委託演練後，才恢復四個固定 Paper timers。Trial timers 與 Live 必須保持關閉。
