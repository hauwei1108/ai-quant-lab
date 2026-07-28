# 夜盤 Price Shock 引擎指紋漂移重新驗證：最終決策影響重掃

## 結論

- Engine 1.20.1的夜盤投資行為已由五個事前情境完整重現。
- 指紋差異分類為`behavior_compatible_schema_expansion`；不是策略規則、訊號方向、部位、損益或05:00歸零行為改變。
- 新Qualification、Protocol、Context與Strategy State已建立；既有前瞻Paper起點與Observation保留。
- Live仍關閉，真實資金仍禁止。
- Codex Automation Tool沒有可用Handler，五個夜盤排程尚未傳播新版綁定；因此新增夜盤風險仍維持阻擋，不能宣稱本決策已完整生效。

## 影響面重掃

| 影響面 | 最終狀態 | 證據／處理 |
|---|---|---|
| 引擎指紋元件 | 已完成 | 唯一變更元件為`evaluate_price_shock_intraday_signal` |
| 基準回測 | 已完成 | `bt-d8a2ea101ef802e49568` |
| 成本壓力回測 | 已完成 | `bt-d656b42756d972017b62` |
| 結構情境 | 已完成 | shock90、reference63、range125均已重跑 |
| 歷史行為重現 | 已完成 | 五個情境除接受的警告文字外全部行為結果相同 |
| 訊號契約 | 已完成 | 05:00後、閉市區間、下一日盤及週末目標皆為零 |
| Validation Qualification | 已完成 | Engine 1.20.1新版不可變資格 |
| Observation Protocol | 已完成 | Protocol 1.1.0 |
| Night Context | 已完成 | Context 1.1.0 |
| Strategy State | 已完成 | 由Strategy CLI更新，仍為Experimental Paper且Live=false |
| Night Workflows | 已完成 | 固定新版Context、Protocol、Fingerprint與零部位欄位 |
| Tool Registry | 已完成 | 登錄現行Fingerprint、重跑證據及實際排程舊綁定 |
| Engine Fingerprint Tool Gap | 已關閉 | 由不可變相容性重新驗證解決 |
| Automation綁定 | **未完成** | `automation_update`回傳`No handler registered for tool` |
| 安全短路 | 已完成 | 版本不一致時fail-closed，新增夜盤風險阻擋 |
| 降低風險動作 | 不受阻擋 | 停損、取消、Risk Exit及04:55強制歸零仍優先 |
| Live權限 | 未改變 | Live=false、real_capital=false |
| 相關測試 | 部分完成 | Backtest 79項及其他120項通過；Broker全套有1項既有日期測試失敗 |
| Repository Audit | 已完成 | `audit-af12d04d082c`，1432項檢查、0項新失敗、4項既有Legacy Gap |
| 版本控制 | 待本掃描後執行 | 驗證後commit及push |

## 未處理項目

未處理項目：1

唯一未處理項目是五個Codex Automation的正式綁定更新。關閉條件記錄於：

`workspace/tool-gaps/2026-07-28-night-automation-requalification-propagation-blocked.md`

在該項目關閉並再次重掃為零前，夜盤策略不得新增風險。
