---
decision_id: initial-investment-mandate-20260725
created_at: 2026-07-25T01:20:00+08:00
owner: AI Hedge Fund Manager
status: approved
decision_type: investment_mandate_and_risk_boundary
---

# 首次 Paper／實盤投資授權

## 待決策事項

在選擇策略與交易契約前，先確認使用者可接受的資金、損失、持倉、頻率與 Agent 自主權界線。

## 建議

- 規劃資本為新台幣 20 萬元。
- 最大峰谷回撤 10%，達到後暫停並要求人類檢討。
- 每日已實現加未實現損失上限 2%。
- 每筆交易事前規劃損失上限 1%。
- 保證金使用率上限 25%。
- 同時間最多一口、單一方向。
- 允許多空、隔夜與週末持倉；策略只使用日盤訊號，持倉期間夜盤仍須監控風險。
- 以三個月滾動窗口追蹤平均每月 1 至 4 次完整進出，不設強制交易配額。
- 禁止攤平、馬丁格爾、無停損、追回虧損而加碼及未驗證的多策略重複曝險。
- 策略及模式獲批准後，Risk Tool 通過的正常委託可由 Agent 自動執行；異常必須通知人類。

## 證據

- 使用者逐項指定 20 萬元資本、允許隔夜／週末、多空及 Risk 通過後自動執行。
- 使用者接受 10%／2%／1%／25% 的建議風險界線。
- Directional Carry 現有 Readiness 使用 100 萬元與一口大型 TX，最大帳戶回撤約 -33.12%，最差單日損益約 -368,200 元，不符合本授權。

## 風險與替代方案

- 停損、Risk Tool 與保證金緩衝不能保證永不追繳；跳空、流動性與券商規則仍可能造成超額損失。
- 現有 Tool 主要支援大型 TX。較小契約在 Product Spec、資料、券商、回測、訊號與 Risk Tool 完整驗證前，不得以手工比例換算取代。
- 可繼續既有 TX Shadow Observation 作為研究證據，但不得視為已符合 20 萬元帳戶的 Paper 資格。

## 批准後影響

- 後續 Research、Validation、Portfolio 與 Paper Readiness 必須引用 `workspace/context/investment-mandate.yaml`。
- 大型 TX 不列入首次實盤候選；Agent 必須評估符合限額的較小契約。
- 本決策不批准 Paper、Simulation、Live、任何委託或實際投入資金。

## 人類決定

使用者於 2026-07-25 明確接受建議風險界線，並確認允許隔夜及週末留倉。

