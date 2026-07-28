---
tool_gap_id: tmf-price-shock-cross-contract-nonconfirmation-engine-20260728
created_at: 2026-07-28T20:39:38+08:00
reported_by: Research Agent
task_id: autonomous-strategy-research
status: open_not_approved_for_platform_work
severity: optional_research
---

# 缺少價格衝擊與跨契約不確認組合 Engine

## 研究目的

檢驗TMF明確近月契約的極端日內價格衝擊，在同一訊號日次近月契約未同向確認時，是否較可能代表近月特有的短期流動性失衡，並能改善次一完整日盤反轉策略相對既有價格衝擊基準的Sharpe與雙向穩定性。

## 已確認的CLI限制

- `backtest health` Run `1bc8e25ec06c48edb44f0f394d663f71`顯示Engine 1.20.1沒有`tx-prior-day-price-shock-cross-contract-nonconfirmation-intraday-reversal`。
- 既有`tx-prior-day-price-shock-intraday-reversal`只使用近月價格衝擊與真實波幅，不驗證次近月獨立前收報酬。
- 既有期限結構Engine使用曲線斜率或Carry狀態，不能替代近月衝擊與次近月不確認的組合條件。
- Market CLI已證明2024-07-29至2026-07-28共有485個完整TMF日盤曲線日，但資料存在不等於Engine已登錄。

## 所需CLI契約

- 建立獨立`engine_id`，不得修改既有價格衝擊或Carry Engine的凍結行為。
- 訊號日只使用當日及以前資料；近月衝擊、真實波幅、次近月前收及所有滾動參考分布不得含未來資訊。
- 近月與次近月必須是Market CLI規則選出的相鄰明確契約；任一契約或次近月前收缺失時維持現金或建立不可變Failed Run。
- 次近月不確認必須按凍結的方向及幅度比例規則確定性計算，不得依回測結果逐日挑選。
- 執行固定使用訊號日明確near契約，次一完整日盤open進場、close退出；換月、到期不安全或缺價不得替換契約。
- 保存近月衝擊、次近月報酬、確認比、Regime、方向別往返、成本、禁止曝險、換月現金、到期安全與收盤歸零證據。
- 比較輸出必須在共同日期及共同成本下同時保留未加過濾的既有價格衝擊基準。
- Golden Tests至少涵蓋無未來資訊、近次月契約選擇、次近月前收缺失、方向／幅度不確認、換月現金、到期安全、禁止Regime零曝險、執行契約缺價硬失敗及日盤收盤歸零。

## 本輪處置

本輪建立1個Idea但不建立正式Candidate、Config、Backtest、Validation或Shadow。未經使用者明確要求進入平台開發模式，不修改任何Tool；未來即使Engine完成，也必須在新研究週期重新做Memory Recall、Library Snapshot與事前選擇。

## 資料重用與權限效果

團隊已看過同商品的價格衝擊與期限結構家族歷史，未來相同歷史只能標記`exploratory_only`或`prospective_required`，不得冒充獨立OOS。本Tool Gap不改變策略生命週期、Portfolio、Risk、Broker、Paper、Simulation、Live或Automation權限。
