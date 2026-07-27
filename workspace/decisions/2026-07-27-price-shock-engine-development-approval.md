---
decision_id: price-shock-intraday-reversal-engine-development-20260727
created_at: 2026-07-27T12:46:11+08:00
owner: AI Hedge Fund Manager
status: pending
decision_type: platform_development_scope
impact_scan_status: completed
unresolved_items: 0
---

# 前一日價格衝擊、次日日內反轉Engine開發批准

## 待決定事項

是否批准進入平台開發模式，為下一個差異化TMF策略建立獨立的：

`tx-prior-day-price-shock-intraday-reversal`

## 批准範圍

- 先定義Backtest與Signal CLI契約。
- 實作只使用訊號日及以前資料的價格衝擊、ATR／真實波幅條件。
- 下一完整日盤反向open-to-close，收盤強制歸零。
- 建立無未來資訊、換月現金、到期安全、缺價硬失敗及禁止Regime零曝險Golden Tests。
- 完成後另開新的Research Cycle，事前建立Candidate與Config才可回測。

## 不包含

- 不代表策略通過。
- 不批准Experimental Paper、Live、資金、風險提高或任何委託。
- 不修改目前TMF Carry Experimental Paper。

## 不批准的結果

維持現行Carry單策略Paper與現金退路；新的第二策略Goal暫停，等待新的資料來源或未來Tool能力。

## 影響掃描

目前Decision尚未批准，因此沒有平台、策略、Paper或權限變更；影響掃描未處理項目為0。若人類批准，必須建立新的實作Decision與完整雙重影響掃描後才可開始。

