---
decision_schema_version: 1
decision_id: daily-research-review-20260929
created_at: 2026-09-29T21:54:28+08:00
owner: AI Hedge Fund Manager
status: approved_in_implementation
impact_scan_status: completed
unresolved_items: 0
decision_type: paper_daily_research_review_and_schedule
decision_source: Owner 在本私人 Thread 經逐題確認每日覆盤目的、範圍、時點、疑點與通知方式後批准方案
investment_decision: false
risk_approval: false
execution_authorization: false
paper_expansion_permitted: false
live_effect: none
---

# 每日策略研究覆盤

## Owner 選定的結果

每個有正式盤前選擇的 TMF 日盤 Paper 交易日，在下一交易日盤前形成簡短覆盤。
只檢查當日實際選用的策略版本或 cash 決定。盤前接受決策時同時保存一至兩條可核對條件；
次日只在條件不符或證據不足時提出可驗證疑點。單日結果不改策略階段、名單、Risk、Broker
或 Paper／Live 權限。同類疑點跨日重複時提醒 Owner；平常結果留在 Dashboard。

## 具體範圍

- 獨立研究覆盤 timer 在台北時間週一至週五 07:45 觸發；用版本化 TAIFEX 日曆定位前一交易日，非交易日及沒有正式選擇的日期不產生覆盤。
- 盤前條件由已接受的市場狀態、最終選擇或 cash 結果機械建立，連同原始決策保存於 canonical append-only SQLite。
- 次日覆盤只讀正式的已接受決策、Regime 確定性核對、日盤結果與完整 Simulation 費稅損益；不足者標明 `UNKNOWN`。券商 CLI 本身不推定策略歸屬；只有已接受決策、同一週期的兩筆精確標籤成交、DayResult 成交數與券商匹配帳本完全一致時，覆盤才將該週期成本後結果用作該選擇的研究線索。
- 同一策略版本的同類疑點，在當日及前四個已覆盤交易日出現至少兩次才主動提醒。必要證據缺失當次提醒。提醒只含去識別狀態，詳情在唯讀 Dashboard。
- 覆盤修正以新增 SQLite 事件指向前版；相同來源重跑冪等。歷史紀錄與逐次輸出不提交 Repository。

## 有界影響檢查

- 權限與 Live：覆盤不提供交易、選策略、Risk、Broker、Execution 或 Live 能力。新 timer 不屬四個 Paper 交易 timers，不改活動 Context、口數、損失上限或隔離。
- 交易與安全：EOD 歸零和對帳先行且維持原終態；覆盤或通知失敗不得修改交易 Terminal，也不得阻止取消、停損、歸零或對帳。
- 資料與通知：SQLite 是唯一正式覆盤證據。Dashboard 唯讀，SNS 僅送重複疑點或必要缺證提醒，不送原始帳戶或秘密。
- 發布與復原：Runtime、Dashboard 與 Host control 分別按 exact 版本發布；確認活動 Paper 的原始狀態，發布或回滾後維持原已批准範圍與四個交易 timers 狀態。只有完整實際次日觸發才能宣稱每日機制已觀察。

## 驗證與限制

目標測試涵蓋 cash、成交、負損益、Regime 不符、缺證據、跨日重複、冪等與追加更正；
正式控制面核對 review timer、service 最終 result／exit code、SQLite 記錄、Dashboard、通知及 Live stopped。
盤前 Regime 核對測試的是當時判斷與固定計算的一致性；策略獲利能力仍需多日、成本與樣本切分的正式研究，不以覆盤單日結果授權升級。
