---
decision_id: agent-owned-wait-period-preparation-20260725
created_at: 2026-07-25T13:13:17+08:00
owner: AI Hedge Fund Manager
status: approved
decision_type: research_and_operational_preparation
impact_scan_status: completed
---

# 等待前瞻證據期間的 Agent 自主工作決定

## 決定

在不新增交易權限、不修改絕對風險上限、不送出任何委託的前提下，由 Agent 自主完成：

1. 對現行 TMF 日內策略補充事前已聲明的極端交易成本壓力證據。
2. 執行新的自主研究漏斗，優先尋找與現行期限結構家族不同的第二策略機制；沒有已登錄 Engine 時建立或引用 Tool Gap，不臨時寫程式回測。
3. 整理首次 Experimental Paper 實際交易日、異常處理及未來第一次 Live 的受控檢核清單。
4. 完成第二次決策影響掃描、相關測試與稽核。

## 不變邊界

- Experimental Paper 繼續使用本地 Paper Broker。
- Live、實際入金與真實委託保持關閉。
- Research Agent 與 Backtest Agent 不得呼叫 Risk 或 Broker Tool。
- 新研究不得宣稱重複歷史資料為獨立 OOS。
- 沒有已登錄 Engine 的構想不得用臨時程式補做回測。

## 影響掃描

第一次與第二次影響掃描已完成，181項Tool測試全部通過，Audit沒有新增失敗，未處理項目為零。本決定沒有擴大任何權限或風險。
