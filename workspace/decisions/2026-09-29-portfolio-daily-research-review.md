---
decision_schema_version: 1
decision_id: portfolio-daily-research-review-20260929
created_at: 2026-09-29T23:07:12+08:00
owner: AI Hedge Fund Manager
status: approved_in_implementation
impact_scan_status: completed
unresolved_items: 0
decision_type: portfolio_paper_daily_research_review_scope
decision_source: Owner 在私人 Thread 明確指定目前正式 Portfolio Paper，並選定日盤、夜盤與跨日持倉全部實際 Exposure
investment_decision: false
risk_approval: false
execution_authorization: false
paper_expansion_permitted: false
live_effect: none
---

# Portfolio Paper 每日研究覆盤範圍

此決定取代 Git 歷史中 `daily-research-review-20260929` 的單一策略日盤範圍。
覆盤對象是目前正式 Portfolio Program 中實際選擇的日盤策略或 cash、實際夜盤策略，
以及已確認的跨日持倉。候選名單中未被選用的策略不列入每日覆盤。

次日盤前顯示簡短結果；日盤、跨午夜夜盤和跨日持有狀態分開列示，保留各自 TAIFEX
exchange trading date 與實際完成時間。當晚夜盤於 04:55 完成後，可列入 07:45
覆盤；尚未平倉的跨日部位只標記持有中，未實現的退出結果為 `not_observed`。
每項實際選擇或進場先保存一至兩條可核對條件；只有條件不符或必要證據不足才產生
待驗證疑點。同策略版本、lane、條件與結果在最近五份覆盤中重複至少兩次時提醒 Owner，
必要證據缺失當次提醒。單日結果不批准策略升級、淘汰或交易權限變更。

## 有界影響

- 來源：日盤沿用 canonical accepted Decision；執行與損益以已部署 Portfolio Runtime 的
  append-only SQLite ledger、精確持倉與平倉身分為準，不從共用帳戶淨額推定單策略結果。
- 安全：Review 只追加研究證據、提供 Dashboard 唯讀檢視及去識別 SNS 提醒；不修改
  Signal、Portfolio、Risk、Broker、Execution、取消、停損、歸零、對帳、既有 timer set 或 Live。
- 發布：先把活動 Portfolio 原始碼整合到 `main`，以活動 exact source 為基準接線與驗證。
  舊單一策略 Review 命令在 Portfolio 接線與獨立 QA 完成前不得自動啟用；Host 安裝維持
  review timer 原狀。新 Runtime 與精確綁定的 Portfolio Program 一起切換並核對成功後，
  由固定 `paper-review-enable` 控制入口核對活動 Release、Paper health、無待處理委託與
  Live stopped，才啟用獨立 timer；不得在 Host 包安裝時自行啟用。來源同步及 Image 建置
  都不等於 Runtime 啟動或完整交易週期觀察。
- 驗證：現金、日盤成交、跨午夜夜盤、跨日持有／平倉、矛盾證據、冪等更正、通知與
  Dashboard 都須有目標測試。正式上線後核對 review timer/service 最終結果與 exit code、
  SQLite、Dashboard、SNS、活動 Portfolio Context／image／timer set 與 Live stopped。
