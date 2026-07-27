---
decision_id: tmf-night-session-track-20260727
created_at: 2026-07-27T22:52:00+08:00
owner: AI Hedge Fund Manager_and_Validation Agent_and_Portfolio Agent
status: approved
decision_type: session_capability_and_strategy_lifecycle_activation
impact_scan_status: completed
unresolved_items: 0
---

# TMF 夜盤 Experimental Paper 作業線啟用

## 決定

依使用者明確指示，保留既有 TMF 日盤雙策略 Experimental Paper，並新增獨立夜盤 Agent 作業線：

- 夜盤交易日以 15:00 開盤日命名。
- 14:15 執行盤前研究與資料檢查。
- 15:00 執行凍結策略訊號、Portfolio 與 Risk 閘門。
- 只有 submitted 委託或開放 Paper 部位存在時，才啟用五分鐘曝險監控。
- 04:55 啟動關閉流程，最晚 05:00 前歸零。
- 05:10 完成對帳、Review、Memory 與異常通知。

第一個完整夜盤 Experimental Paper 交易日為 2026-07-28。

## 策略資格

`tmf-day-price-shock-night-reversal 0.1.0`已由 Strategy CLI 切換為 `experimental_paper`：

- Strategy State SHA-256：`519f231e69f1ed4b1c6d71d5b475820472207a3c9b3ce5d81d77938722211512`
- Qualification SHA-256：`8495b5cc1e17918ca814b4a5bc8d2bc4d362f43d631d3b3885a8019be3265fd1`
- `portfolio_eligible=true`
- `live_eligible=false`
- 真實資金：禁止

截至 2026-07-24 的歷史只能作探索。基準回測為 32 筆往返、價格正規化總報酬 5.47%、最大回撤 -7.01%；每邊 8 點成本情境仍為正。空方 18 筆合計 -1,429 點是正式限制，Paper 必須分方向 Review，不能事後刪除規則。

## 帳戶與安全邊界

- 日盤與夜盤共用同一個 200,000 元 Paper 帳戶風險視角。
- 全帳戶同時最多一口 TMF。
- 每筆正常計畫損失上限 3,000 元，絕對上限 4,000 元。
- 日盤仍有委託或部位時，夜盤不得增加風險。
- 第一階段禁止跨 05:00、跨 Session 與週末持倉。
- Risk Tool 拒絕不可覆寫，Broker Tool 是唯一執行出口。
- Live、正式券商委託、實際入金與跨 Session 曝險仍需使用者另行明確批准。

## 決策影響掃描

- 初次掃描：`workspace/decision-impact-scans/tmf-night-session-track-20260727-initial.yaml`
- 固定點重掃：`workspace/decision-impact-scans/tmf-night-session-track-20260727-final.yaml`
- 233 項自動測試通過。
- Repository Audit 1,315 項檢查、0 個新失敗；保留 4 個既有稽核啟用前缺口。
- 第二次掃描未處理影響項目為 0。

