---
decision_id: market-quote-timestamp-repair-20260729
created_at: 2026-07-29T08:56:00+08:00
owner: AI Hedge Fund Manager
status: approved
decision_type: Market CLI 時間戳相容性修正
impact_scan_status: completed
unresolved_items: 0
supersedes:
  - path: workspace/decisions/2026-07-29-tmf-night-force-flat-clock-mismatch.md
    sha256: 35bc60078c4dc93300660838bbb3cab8a372804680ed647dea184b8d27f874fc
    reason: 報價時鐘相容性修正與正式唯讀驗證完成，並已取得原重大異常Email的Connector送達回執。
---

# Market CLI 報價時間戳相容性修正

## 建議

對 Shioaji Snapshot 的數值時間戳保留標準 Unix timestamp 正規化；只有在標準結果恰好比本機接收時間快八小時，且以台北牆上時間重解後可在既有新鮮度限制內驗證時，才套用受限相容性修正。每筆 Quote 必須封存原始時間戳與採用的正規化方式。

## 證據

- 2026-07-29 04:58 及 08:52 的 TMFH6 唯讀 Quote 都重現 `observed_at` 比 `received_at` 快 28,799 秒。
- 本機台北時間與 UTC 時間一致；永豐 Shioaji 文件定義 Python Snapshot `ts` 為 Unix timestamp。

## 風險與替代方案

- 不採用無條件減八小時，避免掩蓋真正的未來時間戳或時鐘故障。
- 修正只接受「八小時偏移 + 修正後仍在既有資料新鮮度範圍」的聯合條件；其他異常繼續 fail closed。
- 不變更策略、Risk Tool、Broker、Paper 口數、正式環境或任何排程。

## 批准後影響

Market CLI Quote 輸出新增來源時間戳稽核欄位與受限相容性模式；下游仍只接受 `status=ok` 且 `fresh=true` 的報價。

## 決策影響掃描

- 初始掃描：`workspace/decision-impact-scans/market-quote-timestamp-repair-20260729-initial.yaml`
- 最終掃描：`workspace/decision-impact-scans/market-quote-timestamp-repair-20260729-final-rescan.yaml`
- 未處理項目：0

## 人類決定

使用者於 2026-07-29 明確要求直接修正時間問題。
