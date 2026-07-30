---
decision_id: ai-cost-historical-breach-remediation-20260730
created_at: 2026-07-30T10:13:50+08:00
analysis_as_of: 2026-07-30T10:14:30+08:00
owner: AI Hedge Fund Manager
status: approved
decision_type: ai_cost_historical_breach_remediation
impact_scan_status: completed
unresolved_items: 0
---

# 歷史 AI Cost 違規修復結案

## 批准基礎

基金經理人於2026-07-30批准建議版：2026-07-29的
`unplanned_retries_exceeded`必須永久保留為真實歷史違規；在根因、修復、測試與影響面均以
SHA-256綁定後，可標記為`remediated`，使它不再永久阻斷與該事件無關的未來Repository
Release。不得刪除Report、修改Observation、降低成本門檻或宣稱違規未發生。

## 已修復根因

1. Report Terminal文件與Parser對`scheduled-at`的契約不一致：Terminal現在只從不可變Start
   Ledger取得原預定時間，CLI、實作與回歸測試一致。
2. Alert嚴重度別名`major`與正式`major_anomaly`不一致：Report Tool在命令邊界正規化別名，
   並有回歸測試避免再次因輸入別名製造非預期重試。
3. Automation成功只看準時Terminal而不看語意：新版契約另驗證成功Outcome及交易安全狀態，
   `control_plane_unknown`與重大異常不得計入Canary。
4. 交易安全關鍵路徑曾等待非同步治理：新版終態先封存交易安全與Reconcile，Memory、Audit、
   AI Cost、Research與Live Review在其後執行，不得阻止取消、停損或歸零。

## 驗證

- Report與正式Automation E2E：70項通過。
- 全部Tool測試：303項通過。
- 正式1.2.0契約：連續三個日／夜盤離線完整週期及13個排程通過。
- 故障注入：缺前置、遲到、唯一重試、控制面unknown、語意失敗、非同步治理失敗與分層夜盤
  歸零均已覆蓋。
- Provisional Repository Audit只剩本決定要結案的原始AI Cost違規；舊契約與歷史Ledger已
  依原始雜湊驗證，不再因新版Registry而誤判。

驗證Evidence：
`workspace/runs/2026-07-30-operational-semantic-and-night-safety-hardening-offline-verification.yaml`
（SHA-256=`37831d437cce921ed7805d8de60d554a99e1c4eb1f127f90ad8a8d91247d3bd5`）。

## 權限與安全

- 不改變資金、Risk上限、策略資格、Paper擴張或Live權限。
- 不呼叫券商、不建立任何Paper／Simulation／Live委託。
- 原Report、Observation、Incident、Email告警與Audit永久保留。
- 若Remediation Manifest、Decision、Incident或驗證Evidence任一SHA-256漂移，Audit必須
  恢復阻斷。

## 決策影響掃描

- 初次掃描：
  `workspace/decision-impact-scans/2026-07-30-ai-cost-historical-breach-remediation-initial.yaml`
- 最終重掃：
  `workspace/decision-impact-scans/2026-07-30-ai-cost-historical-breach-remediation-final.yaml`
