---
decision_id: tmf-day-intraday-shadow-observation-20260730
created_at: 2026-07-30T09:53:22+08:00
analysis_as_of: 2026-07-30T09:53:22+08:00
owner: AI Hedge Fund Manager
status: approved_pending_propagation
decision_type: architecture_and_automation_scope_change
impact_scan_status: blocked
unresolved_items: 4
---

# TMF 日盤盤中 Shadow 觀察排程

## 決定

基金經理人已確認優先建立獨立的日盤 Shadow 觀察排程。它只用於兩個既有 TMF
Experimental Paper 策略的前瞻研究證據，與現行 Paper Runtime 完全隔離：不得呼叫
Risk Tool、Broker Tool、Portfolio 選擇或建立任何委託、部位、損益或執行授權。

## 已驗證事實

- 既有 Shadow Workflow 只允許每週五盤後，以所有未處理的完整交易日做批次觀察；它不支援盤中
  即時行情、盤中狀態或假設進出。
- 目前兩個 TMF 策略沒有可供 Shadow 使用的 Engine Fingerprint；既有 `backtest fingerprint`
  支援清單也未包含這兩個 prior-day intraday Engine。
- 活動 Paper Context 是 `experimental-paper-tmf-intraday`，不可被拿來當 Shadow Context。
- 目前 Scope 要求日盤、夜盤與跨午夜均保留；本提案只增加日盤研究觀察，不縮減夜盤／跨午夜
  的既有Paper路徑。

## 風險與替代方案

不得重用目前 Paper 的曝險監控Automation，也不得將盤中 Shadow 假設結果送入Risk、Broker或
Portfolio。若只需前瞻策略研究，可維持既有週五盤後批次 Shadow；若要日盤即時觀察，必須先建立
獨立Context、可重現Runtime契約、Engine Fingerprint、成本上限及排程測試。

## 決策影響掃描

- 初次掃描：[tmf-day-intraday-shadow-observation-20260730-initial.yaml](../decision-impact-scans/tmf-day-intraday-shadow-observation-20260730-initial.yaml)。
- 新 Scope 草案：[ai-quant-lab-tmf-paper-1.2.0.yaml](../governance/operating-scope/ai-quant-lab-tmf-paper-1.2.0.yaml)。
- Tool Gap：[2026-07-30-tmf-day-intraday-shadow-runtime.md](../tool-gaps/2026-07-30-tmf-day-intraday-shadow-runtime.md)。
- 目前仍有未處理項目，故本決定不得啟用、建立或修改任何Automation。

## 人類決定

已批准高階方向；日盤觀察頻率、行情呼叫上限與盤中Shadow Runtime契約尚待確認。
