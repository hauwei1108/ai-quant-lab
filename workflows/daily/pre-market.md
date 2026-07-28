# 盤前 Workflow

## 目標

在開盤前依本次任務 Context 完成資料確認、市場狀態、投資提案、風控與委託準備。

## 步驟

1. 總控建立 `workspace/runs/` 執行紀錄並驗證本次 Context 完整。
2. Execution Agent 執行 `broker capabilities`，確認本次模式是否可用。
3. Memory Agent 依決策前時間執行 `memory index` 與任務相關 `memory recall`，將可驗證歷史、矛盾與未知事項交給 Market、Strategy及Portfolio Agent；Recall不得取代當日資料、活動Rules或任何Tool Gate。
4. Market Agent 使用 `assess-market`；必要時呼叫 `market data sync`。
5. Market Agent 產出 Market Regime handoff 與符合 Artifact 契約的不可變判斷。
   - 建立判斷前後依 `workflows/governance/decision-impact-scan.md` 記錄影響面；沒有更新需求也必須保存零影響結論。
6. Strategy Agent 對當日可用且具生命週期資格的策略執行 `strategy evaluate`。
7. Portfolio Agent 使用 `manage-portfolio`，只使用合格 Signal 提出「持有現金」或明確委託，再以 `portfolio record` 封存。
   - Experimental Paper 開倉必須使用活動 Context 指定的委託類型。若為 LMT，價格是最大／最小可接受成交邊界；未觸及即不成交。
   - cash與orders都屬決定，必須引用已完成且未處理項目為零的Decision Impact Scan。
8. 對 Portfolio CLI 產生的每筆 Proposal 執行 `risk evaluate`，保存 Risk Decision。
9. Execution Agent 使用 `execute-orders`，只接受通過風控、符合模式且具備批准的提案。
10. 依不可變Paper Execution Request、Event Chain與最新Snapshot控制盤中曝險監控Automation：
    - 存在submitted委託或開放Paper部位時，優先透過Codex Automation Tool將`ai-quant-lab-tmf-experimental-paper`設為`ACTIVE`；Handler不可用時，依`rules/automation-change-control.md`受控更新既有Automation狀態並重讀驗證。
    - `flat`、零submitted委託且零開放部位時，將該Automation維持或設為`PAUSED`。
    - Automation狀態與投資狀態不一致時停止新增風險；有曝險但無法啟用時建立異常Outbox。
11. 使用 `report daily` 產生盤前摘要與待批准事項。
12. 正常盤前結果不寄Email。只有步驟失敗或需要人類注意的異常，才可先用`report alert`建立Outbox，再依活動Context的Gmail Connector與`report alert-receipt`完成一次性外寄；無回執時只保留Codex與Outbox。

## 當前限制

CLI 實作狀態以 `tools/REGISTRY.yaml` 為準。Market Regime 與 Portfolio 提案仍由 Agent 決定；CLI 只驗證與封存，不替 Agent 做投資判斷。任一步驟無能力時建立 Tool Gap 並停止下游步驟。
