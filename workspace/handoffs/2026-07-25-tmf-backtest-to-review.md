# TMF Backtest → Review 交接

- 執行週期：`research-20260725-tmf-account-fit`
- 時間：2026-07-25T02:02:48+08:00
- 來源角色：Backtest Agent
- 接收角色：Review Agent

## Tool 結果

Backtest Run `bt-7c91d05a2148f80668af` 完整執行，資料、Regime、Product Spec、點值、到期安全與持有契約完整性均通過。基準結果為價格正規化總報酬 −10.43%、Sharpe −0.43、最大回撤 −24.45%，16 筆完整往返。

## 判斷

Candidate 事前要求正報酬與 Sharpe 至少 0.30，因此 `tmf-directional-carry 0.1.0` 已在探索歷史中被否定。沒有執行參數搜尋、提高成本壓力或正式 Validation；策略維持 `idea` 且不可投入 Portfolio。

## 平台／研究改善

TMF 官方每日結算價與 TX 相同，但可用歷史僅約兩年。較合理的責任分離是：

1. TX 保存長歷史、已驗證的 Alpha Signal。
2. TMF 作為20萬元帳戶的較小 Execution Instrument。
3. 以版本化映射、Basis／成交成本／保證金與 Paper 證據驗證執行品質。

這不等於批准映射或 Paper；Portfolio、Risk、Broker 與 Report Tool 必須先能稽核 Signal Product 與 Execution Product 的差異。

## 人類批准

目前不需要。任何策略生命週期升級、啟用 Paper 資本或實盤仍需要人類批准。
