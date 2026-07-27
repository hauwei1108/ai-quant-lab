---
tool_gap_id: small-contract-account-fit-20260725
created_at: 2026-07-25T01:20:00+08:00
reported_by: Portfolio Agent
workflow: 策略研究與 Paper Readiness
step: 20萬元帳戶商品選擇與精確風險重算
status: resolved_tooling_waiting_prospective_evidence
severity: blocking_for_paper
---

# 缺少較小契約的完整帳戶適配能力

## 需要的 CLI 契約

- Market CLI：取得候選小型／微型台灣指數期貨的版本化 Product Spec、交易日曆、日盤資料與契約欄位。
- Broker CLI：以不洩漏帳號的方式查詢候選契約、即時保證金、可交易狀態與下單能力。
- Backtest CLI：使用候選契約的實際點值、價格、成本與換月規則重算完整績效，不得只將 TX 結果按比例縮小。
- Strategy CLI：為通過完整生命週期的候選商品產生凍結日盤訊號。
- Risk CLI：強制執行20萬元、最大回撤10%、每日損失2%、單筆預定損失1%、保證金使用率25%及一口上限。

## 為何阻塞

現有主要研究與 Signal Runtime 以大型 TX 為主，無法證明較小契約在資料、流動性、成本、保證金及成交行為上等同。缺少上述證據時，Portfolio Agent不能依投資授權選出可進 Paper 的商品與策略。

既有 TX Shadow Observation 可繼續，但不解決20萬元帳戶的商品適配問題。

## 不可採用的繞過方式

- 不得直接把大型 TX 的損益按點值比例縮小後宣告合格。
- 不得直接呼叫券商 SDK 或第三方 API 取得未經 CLI 稽核的資料。
- 不得把研究用100萬元情境資本視為使用者已批准資本。
- 不得因希望提高交易頻率而放寬 Risk Tool 或強制下單。

## 建議建立順序

1. 由 Market 與 Broker CLI列出並驗證符合5萬元保證金上限的候選契約。
2. 建立 Product Spec、歷史資料及成本證據。
3. 以20萬元帳戶模型重新回測與驗證策略。
4. 補齊 Signal Runtime、Risk與Paper Broker生命週期後，再提交 Paper決策。

## 2026-07-25 解決紀錄

Tool能力已補齊，不再是平台阻塞：

- Market與Product Spec已支援TMF日盤、期限結構及交易日曆。
- Broker已支援TMF唯讀查詢、Paper Broker、10元點值、保護停損、帳戶快照與Risk Monitor格式。
- Risk Policy 1.2已實作20萬元、分層單日損失、20%最大回撤、40%保證金及一口上限。
- Backtest新增直接使用TMF實際open／close、成本、契約與點值的日內引擎，不再把TX結果按比例縮小。
- Strategy CLI已登錄TMF日內Candidate的確定性引擎契約。

剩餘阻塞是投資證據而非Tool Gap：`tmf-prior-day-carry-intraday 0.1.0`仍為`idea`，須依凍結協議累積252個新完整交易日與20筆新往返，之後才可申請正式Validation。Paper與Live仍未批准。
