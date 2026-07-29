---
gap_id: ai-cost-report-supersession-20260729
created_at: 2026-07-29T13:54:28+08:00
owner: Governance Review Agent
status: open_blocking_audit
severity: medium
---

# AI Cost拒絕報告的更正／取代契約缺口

## 發現

- 13:45 TMF日盤狀態閘門首次成本觀測把Codex Automation控制面查詢列為`no_exposure`的外部能力呼叫，`report ai-cost`因此建立`ai-cost-1b3a75784ae2549e4733.json`並判定硬上限違反。
- 後續依既有工作狀態改以`failed_gate`建立修正版觀測，`report ai-cost`確認路由一致且無硬上限違反。
- Cost Report是不可變Artifact；現有Report CLI沒有針對更正後觀測將原先被拒絕Cost Report標記為已取代、且讓Audit保留完整來源鏈後排除其阻斷效果的契約。

## 影響

- `report audit --cycle 2026-07-29`失敗，唯一阻斷為原先成本報告的完整性／成本治理閘門；不得宣稱本輪治理同步完整通過。
- 此缺口不改變已驗證的零委託、零部位、停止新增風險、監控狀態未知、異常Outbox或送達回執。
- 不得刪除、覆寫或竄改原Cost Report；也不得為了讓Audit通過而改寫Cost Policy、Context或Automation。

## 所需修復

Governance Review進入平台開發模式後，先定義並實作雜湊綁定的Cost Report更正／supersession契約，使Audit能同時保留錯誤Artifact、修正版Evidence與完整稽核鏈；補齊Report CLI測試、CLI文件、Registry、Audit與Decision Impact固定點。修復不得改寫本輪任何不可變Artifact或重送通知。

## 證據

- 初始拒絕Cost Report：`reports/cost/2026-07-29/ai-cost-1b3a75784ae2549e4733.json`
- 修正版Cost Report：`reports/cost/2026-07-29/ai-cost-6896f49e8945b1b2691a.json`
- Audit：`reports/audit/2026-07-29/audit-49978e431311.json`
