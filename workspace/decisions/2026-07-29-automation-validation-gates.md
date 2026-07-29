---
decision_id: automation-validation-gates-20260729
created_at: 2026-07-29T10:00:00+08:00
owner: AI Hedge Fund Manager
status: approved
decision_type: platform_governance_and_quality_gate
impact_scan_status: completed
unresolved_items: 0
---

# 建立 Paper Automation 驗證閘門

## 決定

在不增加交易權限、不調整排程時間、不啟用 Live 的前提下，補齊 TMF
Experimental Paper Automation 的下列驗證：

- Portfolio 至 Risk 的真實 Context 契約測試。
- 日盤與夜盤的離線 Paper Flow E2E 及故障注入測試。
- 排程啟動、完成、時效與必要前置交接的不可變 Run Ledger。
- 排程錯過時段、控制面不可驗證與零曝險／有曝險分流的 fail-closed 驗證。
- 每次相關 Tool、Workflow、Context 或 Automation 綁定變更後都必須執行的發佈閘門。
- 真實交易日 Canary 證據累積與明確的營運就緒判定。

## 範圍與安全邊界

- 本決定只改善驗證、可觀測性、報告與停止新風險的能力。
- 不新增或刪除 Automation；不改變既有排程的時間、頻率、模型、推理強度、環境或通知對象。
- 不建立或送出新的 Paper、Simulation 或 Live 委託。
- Risk Tool、Broker Tool、Kill Switch、Context 限額與 Live 關閉狀態均維持不變。
- 真實時鐘 Canary 僅封存觀測結果；未達時效門檻時必須維持或回到 fail-closed，不得以補單或提高風險補救。

## 驗收標準

1. 新增的 CLI 契約與測試能在離線 Fixture 中覆蓋成功、拒絕、缺少前置、排程延遲、控制面不可驗證及零曝險案例。
2. 實際 Automation 能保存可雜湊驗證的啟動與終態 Run Ledger，不得只以 TOML 的 `ACTIVE` 宣稱已運作。
3. 日／夜盤的後續步驟在必要前置缺失時必須停止新風險並留下可稽核原因。
4. Repository Audit、影響掃描固定點重掃、相關測試與機密掃描全部通過。
5. 真實交易日 Canary 需另以執行證據驗收；在累積前不得聲稱排程準時性已被證實。

## 決策影響掃描

- 掃描紀錄：`workspace/decisions/2026-07-29-automation-validation-gates-impact-scan.yaml`
- 初始未處理項目：7
- 完成前不得視為已完全生效。

## 第二次影響掃描結果

- 同步項目已全部完成，`unresolved_items: 0`。
- 真實交易日 Canary 仍待後續排程累積三個完整市場週期；這是營運證據門檻，不是本次變更的未同步項目。達標前不得宣稱排程準時性已證實。
