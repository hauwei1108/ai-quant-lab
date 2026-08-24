---
decision_schema_version: 1
decision_id: agent-paper-operating-day-module-20260824
created_at: 2026-08-24T15:31:26+08:00
owner: AI Hedge Fund Manager
status: approved
impact_scan_status: completed
unresolved_items: 0
decision_type: shared_runtime_seam_and_external_cli_contract
decision_source: 使用者批准長期單一架構，並明確要求刪除已被取代且不再使用的舊程式
refines:
  - aws-codex-agent-paper-schedule-20260824
authority_effect: none
risk_approval: false
execution_authorization: unchanged_simulation_only
paper_expansion_permitted: false
live_effect: none
---

# Agent Paper Operating Day Module

## Human Decision

1. 日常 Experimental Paper 的時鐘、固定策略、硬上限、失敗退路及每日安全終態，只由一份版本化 Day Plan 定義。
2. Runtime 對外只保留 `quant-cloud-runtime paper-day <action>`；AWS systemd 與 Host script 是受限轉接層，不再各自重寫決策時間或風險規則。
3. Day Plan、Host Control、Decision Handoff 與 Operating-Day Observation 收斂到 `internal/paperday`；SQLite 是每日狀態與通知送達的正式紀錄，CloudWatch 只保留詳細診斷 log。
4. 被新模組取代的 shell decision worker、額外 intraday staging timer、switch 下單路徑、舊 CLI 入口、主機暫存通知標記、舊 Definition 與引用在同一批刪除，不保留相容副本。
5. 對外交易行為不變：固定 `tmf-foreign-options-agreement-only@0.1.0`、TMF 日盤、最多一口、最大計畫損失 TWD 4,000、每分鐘風險檢查、13:45 正常歸零、13:46 獨立安全歸零、Simulation only、Live none、盤中不得換策略。

## Bounded Impact Check

- 權限與資金：不增加權限、不入金、不啟用 Live。
- Risk／Broker／Execution：硬上限與既有唯一 Broker 出口不變；只移除已不可到達的 switch ID。
- Context／CLI／Runtime：Context 綁定 Day Plan SHA；caller 統一改用 `paper-day`。
- 排程／回滾：四個 systemd timer 從 Day Plan 產生；發布與驗證完成前維持 disabled／inactive。
- Secret／通知／資料：OpenAI key 邊界不變；通知去重改寫入 append-only SQLite，不再依賴 Host 暫存 marker。

## Entry Boundary

最終 Source 與精確 Image 通過核心安全測試、同 AWS Runtime 零委託演練、四個 timer 狀態確認及模擬帳戶零部位確認後，才能恢復日常 Paper。任何 Broker、Risk、SQLite、部位、歸零或對帳安全終態不明時保持暫停。
