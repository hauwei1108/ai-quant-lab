# TMF Research → Backtest 交接

- 執行週期：`research-20260725-tmf-account-fit`
- 時間：2026-07-25T02:01:00+08:00
- 來源角色：Research Agent
- 接收角色：Backtest Agent

## 使用資料與 Tool

- Strategy Library Snapshot：`strategy list` Run `3827c4cab54040b38cfddcc4911a95cf`
- TMF Data Status：Market Run `fcdf439d1c754d6c9b20d89eb4745e49`
- TMF Curve History：Market Run `38939fd0404845ad91248b861df07a2c`
- Product Spec：`rules/product-specs/tmf-1.0.0.json`
- Regime Spec：`rules/market-regime/tmf-daily-1.0.0.yaml`
- Candidate：`workspace/candidates/tmf-directional-carry-0.1.0.yaml`
- 固定 Config：`workspace/validation/configs-directional-carry/tmf-dcarry-exploratory-2024-2026.yaml`

## 結論與信心

正式選擇在本輪新 Backtest 前完成：兩個 Idea 中只選 `tmf-directional-carry 0.1.0`。它使用已登錄的 `tx-directional-carry` Engine，目的是驗證 TMF 執行與20萬元帳戶尺度，不是宣稱新的獨立 Alpha。經濟機制可跨契約尺寸重用的信心為中等；對歷史績效獨立性的信心為零。

## 風險、假設及未完成事項

- TMF 歷史只有 483 個日盤觀察，且全期間摘要已被研究流程讀取。
- Candidate 明確標記 `prospective_required`，Backtest 結果不得送入正式歷史 Validation。
- 成本 4／8／12 點為保守研究情境，不是永豐實際成交成本。
- Backtest Agent 不得修改參數、門檻、角色、排名或資料重用揭露。

## 人類批准

本探索回測不需要人類批准；任何 `validated_candidate`、Paper 或交易升級均禁止。
