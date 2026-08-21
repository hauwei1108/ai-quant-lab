---
decision_schema_version: 1
decision_id: agent-paper-retry-after-missed-schedule-20260821
created_at: 2026-08-21T09:20:00+08:00
owner: AI Hedge Fund Manager
status: approved
impact_scan_status: completed
unresolved_items: 0
decision_type: experimental_paper_entry_and_operating_model
decision_source: 使用者在首次排程完全漏觸發後明確要求「把漏做的事都做好」；沿用已完成 Grill 的五條安全線，另批准一次單日重試
supersedes:
  - lightweight-experimental-paper-day-20260820
  - operational-github-agent-paper-day-20260820
  - foreign-positioning-paper-canary-rollout-2026-08-15
authority_effect: one_off_experimental_paper_day_only
investment_decision: repository_defined_fixed_decision_points
risk_approval: false
execution_authorization: aws_runtime_simulation_only
paper_expansion_permitted: false
live_effect: none
---

# Agent Paper Missed-Schedule Retry

## Human Decision

1. Experimental Paper 的目的，是在券商模擬帳戶與真實交易時間跑一天，找出資料、Agent、排程、模擬成交、風控、歸零與紀錄的實際問題；不要求事前證明策略獲利。
2. 只有 Live／真實資金可能開啟、硬口數或損失上限不可強制、無法停止新委託或歸零對帳、活動 Context／唯一策略無法確認、沒有可追查紀錄，才可阻止上 Paper。
3. 完整 Operational Release、獨立 QA、三日 Canary、通知實際送達及無關測試，不是首次單日 Experimental Paper 的進場條件。
4. 進場前只做核心安全測試與同一 AWS Runtime 的一次無委託演練；演練不取得 Market、Portfolio、Risk、Broker、Simulation 或 Live 權限。
5. GitHub Codex 的主要決策點仍為 08:15 與 11:00；每個決策點增加兩個同一不可變決策的喚醒機會。AWS 08:35 起執行，11:20 取用盤中決策；持倉時每 60 秒檢查 Paper 損益與停損。AI 不在盤中持續重新判斷。
6. 正常 13:45 平倉，13:46 獨立歸零與對帳後自動暫停。失敗時先安全歸零再暫停。
7. 當天沒有成交仍暫停且不算完成；再次執行要本人重新批准另一個單日。至少一筆模擬成交、收盤零部位及完整紀錄才算本次目標完成。
8. 2026-08-21 的 08:15／08:20 GitHub schedule 沒有建立任何 Run，固定進場時間已過，因此該日只做安全歸零、對帳與故障修復，不補造訊號或委託。下一個經驗證的正式交易日另批准一次單日 Experimental Paper。

## Bounded Scope

- 唯一策略：`tmf-foreign-options-agreement-only@0.1.0`。
- 商品與 Session：TMF 日盤。
- 最多一口，計畫損失上限 TWD 4,000，盤中不得新進場、換策略、反向或加碼。
- Broker：Shioaji simulation；Live、入金、長期 AWS Access Key及提高風險上限全部禁止。
- 第一天之後不自動延長，不自動升級 Qualification 或 Live。
- 不把 GitHub Personal Access Token、OpenAI Key 或長期 AWS Key放入 AWS；排程漏觸發時由 AWS 固定安全操作歸零、對帳及停用。

## Implementation Direction

- 新增 `rules/experimental-paper-entry.md` 作為所有 Experimental Paper 的輕量入口；每個策略仍需精確 Context、版本與自身硬上限。
- AWS 啟用改用輕量 entry evidence 與同身分零委託 smoke，不再要求 Frozen QA Plan／Canary Entry QA Decision。
- 嚴格 Operational Release／獨立 QA 保留給 Qualification、擴大 Paper、Risk／Broker 行為變更與 Live。
- 被取代的首次 Paper 三日自動執行與嚴格進場引用從目前工作樹移除。
- GitHub 同一階段的多次喚醒共用不可變 S3 key 與同一 retry attempt；已發布後不得再次叫起 Codex 或覆寫決策。
- AWS 狀態輸出必須包含 Paper timer 與 service 的最後結果；正式控制面另提供只會降低風險的 safe-close。
