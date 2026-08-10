# 每日自主研究投資團隊 Workflow

## 目的

在尚無 Paper 合格策略時，仍由 Agent 每個交易日完成市場判斷、凍結策略訊號、現金決策、報告與稽核。此 Workflow 不送單、不呼叫 Risk 或 Broker，不代表 Paper Trading。

固定 Context：`workspace/context/daily-research-operations-1.1.0.yaml`。舊的無版本Context只保留供歷史Evidence驗證，不得直接修改。

## Agent 狀態機

```text
initialized
  → market_data_ready
  → regime_recorded
  → signals_recorded
  → portfolio_cash_recorded
  → report_generated
```

任一步驟失敗、證據雜湊不符、資料尚未完整或日期為休市日，必須轉為：

- `waiting_no_complete_market_session`
- `stopped_data_integrity`
- `stopped_tool_gap`

停止狀態不得繼續下游，也不得用臨時程式或第三方 API 補洞。

## 執行步驟

1. 總控 Agent 讀取 `skills/run-investment-team/SKILL.md`、本 Workflow、Context，以及`rules/README.md`路由出的直接相關規則與Agent定義；不得預載整個`rules/`。
2. Memory Agent 以本次決策前時間建立 Index 與 Recall，提供相關歷史、相似研究及矛盾；Recall 不取代當日 Evidence 或策略資格。
3. 以 `market data status` 檢查 TX 資料；必要時只透過 `market data sync` 同步。
4. 以 Market CLI 將 `summary`、Regime 必要 `indicators` 保存為證據 Artifact。
5. Market Agent 依版本化 Regime Spec 判斷兩維 Regime，依 `workspace/templates/market-agent-regime.yaml` 建立不可變 Artifact。CLI 只供證據，不代替判斷。
6. 以 `strategy list` 找出具確定性 Runtime 的策略；Research Signal 可使用研究合格策略，Paper Signal 另須 `experimental_paper` 以上且 `portfolio_eligible=true`。未支援 Runtime 的策略只記錄 Tool Gap，不得臨時重寫。
7. Portfolio Agent 依 Regime、Signal 與生命週期決定現金；目前 Context 禁止 orders。依模板建立 Agent Decision，再以 `portfolio record` 驗證並封存。
8. 寫入 `workspace/runs/<cycle>-daily-research-team.yaml`，列出每個 Agent、CLI Run ID、Artifact 雜湊、狀態與停止原因。
9. 執行 `report daily --cycle <cycle>`；本流程沒有交易副作用，不執行全Repository `report audit`。全域Audit只在使用者明確要求、Repository維護或Milestone時手動執行。
10. 向 AI Hedge Fund Manager 回報結論、風險、資料狀態與待批准事項；沒有重大事項時不要求批准。

## 升級邊界

- 本 Research Context 不得自行切換為 Paper。Mandate 2.0 下，Agent 可在另一個明確 Experimental Paper Context 與全部 Qualification Gate 通過後自主啟用 Paper；Live、入金與提高硬上限仍須人類批准。
- 本 Workflow 不得因 Signal 非 flat 自動升級策略。
- 未來一旦有 Paper 合格策略，必須建立新的 Paper Context 與 Workflow 版本；不可直接修改本研究 Context 的權限。
