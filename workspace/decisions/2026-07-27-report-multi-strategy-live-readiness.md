---
decision_id: report-multi-strategy-live-readiness-20260727
created_at: 2026-07-27T19:51:12+08:00
owner: AI Hedge Fund Manager
status: approved
decision_type: platform_tool_contract_repair
impact_scan_status: completed
unresolved_items: 0
---

# Report CLI 多策略 Live Readiness 修復

## 決定

依使用者「那就修」的明確批准，擴充 `report live-readiness`，使其能以確定性、失敗關閉方式驗證：

- Context `strategies` 清單內任一策略，而非只讀舊式 `strategy` 相容欄位。
- Context 內的多策略投資組合政策及其全部成員策略。
- Strategy State、Context成員引用、Protocol、六個Evidence Domain與全部宣告SHA-256。
- 舊式單策略Assessment相容性，但不得因此放寬Live建議條件。

## 權限與風險邊界

- 不修改策略內容、資格、生命週期、資金或風控上限。
- 不修改Paper Context、活動Selector、Automation排程或券商權限。
- 不啟用Live、不入金、不送單。
- `recommend_first_live`仍只是一項待人類批准建議，不能直接取得Live權限。
- 任何策略成員、Policy、Protocol或SHA-256不一致時一律拒絕驗證。

## 預定同步

- 更新 `tools/report/CLI.md` 契約。
- 更新 `workflows/live/readiness.md` 與Assessment模板。
- 更新 `tools/report/bin/report.py` 與測試。
- 更新 `tools/REGISTRY.yaml`。
- 建立原Tool Gap的不可變解決紀錄、Run、Handoff及最終決策影響重掃。

## 決策影響掃描

- 初始掃描：`workspace/decision-impact-scans/report-multi-strategy-live-readiness-20260727-initial.yaml`
- 最終重掃：`workspace/decision-impact-scans/report-multi-strategy-live-readiness-20260727-final.yaml`
- 測試：8個Tool共219項通過，其中Report Tool 29項、Live Readiness聚焦測試10項。
- 實際驗證：Context 1.4.0的兩個策略與Portfolio三份Assessment均`verified: true`；投資結論仍為`insufficient_evidence`。
- Repository Audit：1224項檢查、阻斷失敗0；保留4個既有`legacy_pre_audit_integrity`缺口。
- 未處理項目：0。
