---
handoff_id: platform-to-operations-risk-live-readiness-repair-20260728
created_at: 2026-07-28T07:26:30+08:00
source_agent: Platform Agent
target_agent: Review Agent_and_Validation Agent_and_Portfolio Agent
status: completed
decision_id: risk-monitor-live-readiness-tool-repair-20260728
---

# Risk Monitor 與 Live Readiness 修復交接

## 已完成

- `risk monitor` 現在對相同 Context、Snapshot、Policy 與同一檢查狀態重用同一不可變 Decision。
- Snapshot 時效狀態改變時會建立新的 Decision，不會重用過時核准。
- 非 dry-run 的 `data.sha256` 已等於實際 Decision 檔案 SHA-256。
- `report live-readiness` 已接受 Assessment 明確綁定的版本化夜盤 Context，不切換同時運行的日盤 selector。
- 實際夜盤結果已為 `verified: true`、`context_selection_source: explicit_versioned_context`，投資結論仍為 `insufficient_evidence`。

## 安全狀態

- 修復後重跑的既有共用 Snapshot 已超過 15 分鐘時效，Risk 正確拒絕；不得覆寫。
- 帳戶 Evidence 仍顯示零口，但過期 Snapshot 不能授權新增風險。
- 曝險監控 Automation `ai-quant-lab-tmf-experimental-paper-3` 維持 `PAUSED`。
- Live 未啟用、策略 Lifecycle 未變、沒有資金或委託效果。

## 下一次例行使用

- 下一個完整夜盤週期必須使用新鮮 Broker Snapshot 再跑 `risk monitor`。
- Validation 與 Portfolio Agent 應建立新的不可變 Assessment，不修改 2026-07-27 歷史 Assessment。
- 只有新鮮 Risk 通過且 Live Evidence 結論另行達到 `recommend_first_live` 時，才可向人類提出第一次 Live 批准；Tool 不會自行啟用。
- 8-Tool 全套另發現一項 Broker 04:55 測試時鐘耦合，已獨立記錄，不得藉此放寬正式 Broker 時序檢查。
