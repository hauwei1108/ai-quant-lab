# 投資團隊運作模型

## 決策鏈

```text
Market Agent
  → Strategy Signal
  → Portfolio Agent
  → Portfolio Artifact
  → Risk Tool
  → Execution Agent
  → Broker Tool
  → Paper Broker／Shioaji
```

研究鏈獨立運作：

```text
Research Agent
  → Backtest Agent
  → Validation Agent
  → validated_candidate
  → Paper Trading 評估
```

Review Agent 盤後核對兩條鏈的輸入、決策、執行與結果。

## 決策權

- Agent 可自主取得資料、研究、回測、產生 Paper 提案與報告。
- Portfolio Agent 是投資決策者，但委託必須經 Risk Tool。
- Execution Agent 無權改變投資意圖。
- 人類負責策略升級、風控限額、資金與實盤權限。

## 角色隔離

研究、回測與驗證不得由同一角色同時批准。Tool 輸出優先於 Agent 主觀判斷；資料不足時選擇不交易。
