---
decision_id: price-shock-intraday-reversal-engine-development-approved-20260727
created_at: 2026-07-27T13:15:51+08:00
owner: AI Hedge Fund Manager
status: approved
decision_type: platform_development_approval
impact_scan_status: completed
unresolved_items: 0
supersedes:
  path: workspace/decisions/2026-07-27-price-shock-engine-development-approval.md
  sha256: 1cbc9f7366c1604a51e129d5fa987e94a38803ce1ac031ac3122497235a794cb
---

# 價格衝擊日內反轉 Engine 限定開發批准

## 待決策事項

是否批准進入平台開發模式，建立獨立的：

`tx-prior-day-price-shock-intraday-reversal`

Backtest 與 Signal Engine，供後續受治理研究使用。

## 建議

批准限定開發範圍。先固定 CLI 契約與 Golden Tests，再實作確定性計算能力；完成後必須另開 Research Cycle，事前凍結 Candidate 與 Config，才可使用新 Engine 產生回測證據。

## 證據

- 現有 Carry、Breakout、Confirmed Reversion 與 Bull Low Carry 均未提供符合目前帳戶、EOD-flat 與互補性要求的第二個策略。
- Research Agent 已提出與期限結構 Carry 不同的價格行為假設：前一完整日盤價格衝擊後，測試次一完整日盤 open-to-close 反轉。
- 既有 `tx-prior-day-carry-intraday` 的訊號是期限結構，不能用 Config 假裝成價格衝擊，否則會混淆 Engine 家族與研究試驗。
- Tool Gap：`workspace/tool-gaps/2026-07-25-prior-day-price-shock-intraday-reversal-engine.md`。

## 風險與替代方案

- 新 Engine 只提供資料、確定性計算與訊號預覽，不選擇策略、不配置資金、不建立委託。
- 訊號只能使用訊號日及更早資料；次日 open、close 或報酬不得進入訊號。
- 執行契約不確定、換月、到期不安全、缺少 open／close、Regime 禁止或不確定時，必須維持現金或 fail-closed，不得替代契約、補值或使用 settlement。
- 替代方案是維持目前 Carry 單策略 Experimental Paper；不為了增加交易頻率而降低 Gate。

## 批准後影響

- 新增 Backtest 與 Signal CLI 契約、Engine 實作、Strategy Engine 路由及 Golden Tests。
- 更新 Tool Registry 與 Engine 版本。
- 完成後關閉對應 Tool Gap，並建立平台到 Research Agent 的可稽核交接。
- 不修改目前 TMF Carry Experimental Paper、Paper Context、Risk Policy、資金、Automation、Broker 或 Live 權限。

## 決策影響掃描

- 掃描紀錄：`workspace/decision-impact-scans/price-shock-engine-development-approved-20260727.yaml`
- 第一次掃描需要同步：8 項，已全部完成。
- Engine 1.17.0、Backtest／Signal／Strategy 路由、Registry、Golden Tests、Tool Gap Resolution 與 Research Handoff 均已同步。
- 197 項 Tool 測試全數通過；Repository Audit 為 1084 項檢查、0 項阻斷失敗、4 項既有非阻斷歷史缺口。
- 第二次掃描發現原 Tool Gap 已被不可變 Memory Index 綁定；原檔已恢復原雜湊，改以新 Resolution Artifact 關閉，重掃後沒有未處理項目。
- 未處理項目：0。

## 人類決定

AI Hedge Fund Manager 於 2026-07-27 回覆「A」，批准上述限定平台開發範圍。此批准不代表策略通過、Experimental Paper、Live、提高資金或提高風險。
