---
name: assess-market
description: 讓 Market Agent 依任務範圍、版本化 Regime 規格與 market CLI 證據，分別判斷台灣期貨的方向 Bull／Bear／Sideway 與波動 High／Normal／Low，並建立可交接的 Market Regime。當盤前流程、盤中重新評估或 Portfolio Agent 需要市場狀態時使用。
---

# 評估市場狀態

1. 依`rules/README.md`只讀取本次市場、資料完整性與Context直接相關的規則、本次明確指定的版本化Context及`agents/market/AGENT.md`；不得預載整個`rules/`。沒有指定Context時才使用`workspace/context/active-task.yaml`選取且驗證的預設Context及其`current-task.yaml`鏡像。
2. 若本次 Workflow 提供 Memory Recall，先驗證截止時間與來源；它只供歷史比較，不得取代當日 Evidence 或 Regime 門檻。
3. 讀取任務指定的 `rules/market-regime/` 版本，不得在當日判斷中臨時改門檻。
4. 使用 `tools/market/CLI.md` 列出的唯讀命令確認資料時間、行情與指標。
   夜盤盤前若Context要求營運Session Evidence，必須使用永豐唯讀明確近次月各300根
   完整日盤一分鐘K棒；FinMind只作歷史資料與延遲對帳。資料相依性重試耗盡、時間映射
   不唯一或來源對帳不一致時輸出`uncertain`並停止新增風險。
5. 區分日盤、夜盤、契約月份與資料截止時間。夜盤交易日以15:00開始日為準；凌晨00:00至05:00映射回前一交易日，當期夜盤只有在次日05:00後才可視為完整。
6. 分別判斷方向與波動，列出支持證據、反例及各自信心；資訊衝突時降低信心或輸出 `uncertain`。
7. 將判斷寫入Market Regime domain artifact，直接交給Portfolio Agent；不另製例行Repository Handoff。

輸出必須包含方向 Regime、波動 Regime、整體信心、資料截止時間、規格版本、主要證據、反例與重新評估條件。

資料過期、CLI 缺失或結果無法重現時停止，不得以主觀市場評論取代。
夜盤盤前判斷使用已完成日盤作訊號，不得讀取尚未完成的當期夜盤結果或未來執行價格；
營運Session Evidence不得進入Research或歷史Backtest。
