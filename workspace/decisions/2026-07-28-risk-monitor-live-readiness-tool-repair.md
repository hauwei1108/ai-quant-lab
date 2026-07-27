---
decision_id: risk-monitor-live-readiness-tool-repair-20260728
created_at: 2026-07-28T07:17:27+08:00
owner: Platform Agent
status: approved
decision_type: platform_tool_contract_repair
impact_scan_status: completed
unresolved_items: 0
---

# Risk Monitor 與 Live Readiness Context Selector 修復

## 決定

依使用者「我授權修復」的明確批准，修復下列兩項既有 Tool Gap：

- `risk monitor` 對相同 Context、Snapshot、Policy 與相同風險檢查狀態產生可重播的 Decision ID；Snapshot 從有效轉為過期或其他檢查狀態改變時，建立新的不可變 Decision。
- 非 dry-run 的 Risk Decision `data.sha256` 必須等於實際 `data.artifact` 檔案位元組的 SHA-256。
- `report live-readiness --context` 接受 Assessment 以路徑與 SHA-256 明確綁定的版本化 Paper Context，不要求該 Context 覆寫同時運行工作的全域 Selector。
- Live Readiness 輸出必須明示 `explicit_versioned_context` 或 `active_task_selector`。

## 權限與風險邊界

- 不修改風控門檻、投資策略、Context、Protocol、Portfolio Policy、資金或商品。
- 不切換 `active-task.yaml` 或 `current-task.yaml`，不混用日盤與夜盤 Context。
- 不啟用 Live、不入金、不登入正式帳務、不送出正式或 Simulation 委託。
- `recommend_first_live` 仍只是一項建議，第一次 Live 仍需人類批准。
- 修復完成、測試、Audit 與第二次影響掃描通過前，維持零曝險並停止新增風險。

## 預定同步

- 更新 `tools/risk/bin/risk.py`、`tools/risk/CLI.md` 與回歸測試。
- 更新 `tools/report/bin/report.py`、`tools/report/CLI.md` 與回歸測試。
- 更新 `workflows/live/readiness.md` 與 `tools/REGISTRY.yaml`。
- 為兩份歷史 Tool Gap 建立獨立不可變 resolution。
- 重新執行實際夜盤 Risk Monitor、Live Readiness、Report Audit 與決策影響重掃。

## 決策影響掃描

- 初始掃描：`workspace/decision-impact-scans/risk-monitor-live-readiness-tool-repair-20260728-initial.yaml`
- 最終重掃：`workspace/decision-impact-scans/risk-monitor-live-readiness-tool-repair-20260728-final.yaml`
- Risk Tool 27/27、Report Tool 34/34 聚焦測試通過。
- 真實 Risk 重播使用同一 Decision ID 與實際檔案 SHA-256；Snapshot 已過期，因此維持不可覆寫的 rejected。
- 真實夜盤 Live Readiness 已為 `verified: true` 與 `explicit_versioned_context`，投資結論仍為 `insufficient_evidence`。
- Repository Audit 1,372 項檢查、阻斷失敗 0；保留 4 項既有 legacy gap。
- 8-Tool 全套發現一項與本修復無關的 Broker 04:55 測試時鐘耦合，已獨立建立 Tool Gap；排除該已知測試後 243/243 通過。
- 未處理同步項目：0。
