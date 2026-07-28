# 夜盤 Price Shock 引擎指紋漂移重新驗證：初始決策影響掃描

## 決策

- 使用者已明確要求：若需要，立即重新驗證。
- 現行引擎指紋與既有夜盤資格不同；在相容性重新驗證完成前，受影響策略不得新增風險。
- 本次只允許透過既有 CLI 重跑證據；不得直接修改回測結果或既有不可變資格。

## 初始影響面

| 影響面 | 初始狀態 | 預定處理 |
|---|---|---|
| 引擎指紋元件 | 已定位 | 保存新舊元件差異與語意比對 |
| 基準回測 | 待處理 | 以現行引擎重跑 |
| 成本壓力回測 | 待處理 | 以現行引擎重跑 |
| 結構情境回測 | 待處理 | 重跑 shock90、reference63、range125 |
| 訊號契約 | 待處理 | 以歷史 as-of 重跑並核對夜盤語意 |
| Validation Qualification | 待處理 | 相容時建立新版不可變資格 |
| Observation Protocol | 待處理 | 相容時建立新版協議 |
| Night Context | 待處理 | 建立新版並更新完整雜湊綁定 |
| Strategy State | 待處理 | 只透過 Strategy CLI 更新 |
| Night Workflows | 待處理 | 更新 Context／協議版本及雜湊 |
| Codex Automations | 待處理 | 只透過正式 Automation 管理能力更新 |
| Automation Registry | 待處理 | 與實際 Automation 設定及雜湊同步 |
| Tool Gap | 待處理 | 完成後關閉或保留明確阻擋 |
| 測試與 Audit | 待處理 | 執行相關測試及全域 Audit |
| 版本控制 | 待處理 | commit、push、遠端 SHA 核對 |

## 初始未處理項目

未處理項目：14

本文件是執行前快照，不代表決策已完整生效。完成同步後必須另建最終掃描。
