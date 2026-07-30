---
decision_id: night-pre-session-market-evidence-remediation-20260730
created_at: 2026-07-30T18:19:32+08:00
owner: AI Hedge Fund Manager
status: approved
decision_type: operational_market_data_and_automation_remediation
impact_scan_status: completed
unresolved_items: 0
---

# 夜盤盤前行情證據與資料治理修復

## 決定

夜盤14:15盤前不再把尚未到齊的FinMind同日日盤資料當作唯一前置。改由Market CLI透過既有批准的
Shioaji正式環境唯讀登入，取得指定明確近月與次近月契約的完整08:45至13:45一分鐘K棒，
建立不可變Session Evidence。FinMind保留為歷史回測及盤後延遲對帳來源。

## 固定邊界

- Shioaji只讀市場資料；不查詢帳戶、委託、成交或持倉，不啟用CA，不下單。
- 每次夜盤盤前最多三次短間隔K棒取得，禁止盤中輪詢。
- Session Evidence必須驗證明確相鄰契約、300根連續一分鐘K棒、08:46首根與13:45末根、
  時區正規化、OHLCV完整性及內容雜湊。
- Strategy Runtime只能在Paper／Live的前瞻Signal路徑使用通過驗證的Session Evidence；
  歷史Backtest資料與凍結參數不變。
- FinMind同日期再次同步必須建立新Snapshot與Manifest，不得覆寫先前Agent實際看過的Evidence。
- 盤後對帳不一致時停止後續新增風險並告警；不得回寫已完成的Signal、Portfolio、Risk、
  Execution或Transaction Ledger。
- Live、資金、口數、絕對Risk上限及Agent交易權限完全不變。

## 理由

2026-07-30夜盤盤前於14:20取得的FinMind資料只有`after_market`，而過去完整雙Session資料約在
18:49後才取得。14:15盤前與15:00進場若依賴同日FinMind `position`，存在結構性時序衝突。
同日18:17的唯讀驗證確認Shioaji K棒可回傳TMFH6及TMFI6各300根完整日盤一分鐘K棒，
時間範圍為08:46至13:45；此能力適合一次性盤後Session取證，不作即時輪詢。

## 風險與替代方案

- Shioaji K棒可能延遲或中斷：以三次有界重試後fail closed處理，不以舊資料或單筆Snapshot補值。
- Shioaji與FinMind可能因修訂或彙總方式不同：保存兩者原始證據，對帳不一致即停止下一輪新風險。
- 不採把盤前延後至FinMind通常到齊後；該時點已晚於15:00夜盤開盤，無法服務當日夜盤。
- 不採直接覆寫FinMind同日分區；這會破壞決策可重建性。

## 批准後影響

- 新版Operating Scope、Night Context、Operating Protocol及Automation Validation Contract。
- Market、Backtest與Strategy CLI契約及測試。
- 夜盤Engine Fingerprint相容性重現與Experimental Paper重新資格確認。
- 夜盤七個Automation綁定及日盤盤後對帳Prompt。
- Tools Registry、Operational Preflight、Tool Gap Resolution、Audit及版本控制同步。

## 生效結果

- Market CLI已能透過Shioaji正式環境唯讀市場資料建立近月與次近月各300根完整日盤K棒的
  不可變證據，實際2026-07-30資料在第一次嘗試即通過，未查帳、未訂閱交易回報且未下單。
- Backtest Engine 1.21.0以五組原凍結Config重現既有歷史結果；營運Session Evidence只允許
  前瞻Paper／Live Signal使用，Research與歷史Backtest仍禁止。
- `tmf-day-price-shock-night-reversal 0.1.0`已在不重置既有Paper起點、不增加口數與Risk的
  條件下重新取得Experimental Paper資格。
- Night Context 1.2.0、Protocol 1.2.0、Automation Contract 1.3.0及Risk Binding 1.2.0
  已完成同步；八個受影響Automation已由正式Tool更新並逐一核對設定。
- 完整Tool測試310項通過，Repository Audit 2055項檢查無阻斷失敗。
- 2026-07-30已開始的夜盤不回補、不在盤中增加風險；第一個可驗證完整新週期為
  2026-07-31。控制面設定成功不等於Scheduler已執行，Runtime Canary仍須未來三個完整週期。
- Live、資金、口數、絕對Risk上限、Broker寫入能力與Agent交易權限均未變更。

## 決策影響掃描

- 初次掃描：`workspace/decision-impact-scans/night-pre-session-market-evidence-remediation-20260730-initial.yaml`
- 最終固定點掃描：
  `workspace/decision-impact-scans/night-pre-session-market-evidence-remediation-20260730-final.yaml`
- Git同步後重掃：
  `workspace/decision-impact-scans/night-pre-session-market-evidence-remediation-20260730-post-sync.yaml`
- 未處理項目：0。

## 人類決定

使用者於2026-07-30明確回覆「我同意你做修復」，批准前一輪說明的Shioaji當日日盤證據、
FinMind延遲對帳、來源不一致fail closed、資料相依性重試及不可變Market Snapshot方案。
