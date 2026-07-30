---
gap_id: night-pre-session-same-day-market-evidence-latency-20260730
created_at: 2026-07-30T17:47:55+08:00
reported_by: Review Agent
workflow: workflows/night/pre-session.md
step: 夜盤盤前取得當日 08:45–13:45 日盤完整行情證據
status: open_blocking_night_new_risk
severity: high
---

# Tool Gap：夜盤盤前缺少可及時取得的當日日盤完整證據

- Gap ID：`night-pre-session-same-day-market-evidence-latency-20260730`
- 狀態：`open_blocking_night_new_risk`
- 發現日期：2026-07-30
- 影響 Workflow：`workflows/night/pre-session.md`
- 影響步驟：夜盤盤前取得當日 08:45–13:45 日盤完整行情證據

## 缺少的 CLI 契約

Market CLI 必須能在夜盤盤前截止時間前，透過已核准的唯讀行情來源，產生可稽核的當日日盤完整 Session 證據，至少包含：

- 商品與實際契約。
- Session 起訖時間與 `Asia/Taipei` 時區。
- OHLC、交易量、來源時間戳與完整性判定。
- 來源、內容雜湊、取得時間及不可變 Artifact 路徑。
- FinMind 延遲資料到齊後的對帳結果。
- 來源不一致時停止新增風險並告警。
- 資料相依性重試窗口；不得與「排程未開始」重試混為同一機制。

## 為何阻擋

2026-07-30 的夜盤盤前 Transaction 已在 14:25 前安全結束，但 14:20 取得的 FinMind `TaiwanFuturesDaily/TMF` Artifact 只有 `after_market`，沒有完整 `position` 日盤 Session。Market Regime 因此只能使用 2026-07-29 的最近完整日盤摘要，策略訊號回傳 `signal_date_unavailable`，Portfolio 決策只能維持現金。

同一資料集在 2026-07-27、2026-07-28、2026-07-29 的完整雙 Session Artifact，分別約在 18:49 後才取得。現行夜盤盤前排程位於 14:15，晚於日盤收盤但早於既有 FinMind 完整資料可用時間，因此這是結構性時序衝突，不是增加一次排程重試便能修復。

## 已驗證 Evidence

- `workspace/automation/run-ledger/2026-07-30/night-pre-session/20260730T141500+0800-terminal.json`
  - SHA-256：`ad71ff643030d0a22bd97abf090a6bc5fe8b0d3784e8930ccf1ced18b0fd85ec`
  - Outcome：`blocked_missing_dependency`
  - Transaction state：`safe_cash`
- `workspace/runs/2026-07-30-tmf-night-pre-session-safe-cash.yaml`
  - SHA-256：`3f47c2526c924dd4117f25883346662832ce1bddc3f637fdf622a64a4f941880`
- `workspace/data/market/finmind/TaiwanFuturesDaily/TMF/2026-07-30_2026-07-30.manifest.json`
  - SHA-256：`2c278c3578422e8c98209c15a747c076d1e2ebd2e02512bb72df862f751f3971`
  - Sessions：`after_market`
- `workspace/automation/run-ledger/2026-07-30/night-entry-state-gate/20260730T150000+0800-terminal.json`
  - SHA-256：`093283920a8be66fee10d1d929c69e73397fefb22f31616f3ece7e0da3482764`
  - Outcome：`blocked_missing_dependency`
  - Transaction state：`safe_cash`

## 禁止替代作法

- 不得拿前一交易日摘要冒充當日日盤完整證據。
- 不得使用尚未完成的當夜夜盤資料產生盤前訊號。
- 不得在投資 Workflow 直接呼叫第三方 API 或匯入 SDK。
- 不得覆寫既有不可變市場資料 Artifact。
- 不得在截止後補做交易或重寫已完成的 Transaction Ledger。
- 零曝險時不得只為顯示排程運作而人工啟用高頻監控。

## 建議處理順序

1. 先定義 Market CLI 的當日日盤 Session Evidence 契約。
2. 以 Shioaji 唯讀行情作為即時營運證據候選；FinMind保留為歷史回測與延遲對帳來源。
3. 建立來源一致性、時區、缺資料、晚到資料與不可變 Artifact 測試。
4. 完成基金經理人的架構範圍確認與決策影響掃描。
5. 通過 Operational Preflight 後，才更新夜盤盤前 Automation。
