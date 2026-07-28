---
decision_id: prospective-paper-signal-window-20260728
created_at: 2026-07-28T08:48:00+08:00
owner: AI Hedge Fund Manager
status: approved
decision_type: platform_signal_runtime_contract_repair
impact_scan_status: completed
unresolved_items: 0
---

# 前瞻 Paper Signal 日期契約修復

## 決定

依使用者「好的修正」的明確批准，採用「歷史Config期間與營運Signal資料截止日分離」契約：

- Backtest Signal預設仍只接受Config的`start_date`至`end_date`。
- 只有明確`--allow-prospective-as-of`可使用`end_date`之後、截至指定`as_of`的新完整市場資料。
- Strategy Tool只對已通過既有生命週期與Portfolio資格的`paper`／`live` purpose提出該明確請求。
- `research`不得使用前瞻延伸；早於Config `start_date`的日期在任何情況都拒絕。
- Signal輸出與不可變Artifact必須揭露Config期間、`as_of`、資料截止日及延伸狀態。

## 不變邊界

- 不修改策略數學、參數、歷史Config、Backtest、Validation、Qualification或Strategy State。
- 不修改活動Context、Portfolio Policy、Risk、Broker、Automation時程、資金與Live權限。
- 本次只做dry-run驗證，不重跑、不補做、不改寫2026-07-28已停止的盤前投資決定。
- 不建立Signal Artifact、Portfolio決定、Risk Proposal、Execution Authorization或Paper委託。

## 驗證結論

- Backtest 79/79與Strategy 24/24聚焦測試通過。
- 兩個日盤Experimental Paper策略均可在不修改Config下，以2026-07-27資料完成Paper dry-run，日期契約均顯示Config結束2026-07-24、資料截止2026-07-27。
- 兩個dry-run的原始與有效訊號均為`flat`；這只證明Runtime可用，不是補做今天的投資決定。
- Research使用相同Config與2026-07-27日期仍正確拒絕`signal_date_outside_config`。
- 歷史Config與Strategy State的SHA-256均未改變。

## 決策影響掃描

- 初始掃描：`workspace/decision-impact-scans/prospective-paper-signal-window-20260728-initial.yaml`
- 最終重掃：`workspace/decision-impact-scans/prospective-paper-signal-window-20260728-final.yaml`
- 新發現的既有夜盤指紋漂移已獨立記錄，不混入本次日盤修復，也不得讓受影響夜盤策略依舊指紋增加風險。
- 未處理的本次同步項目：0。
