---
decision_id: production-trading-agent-deferred-roadmap-20260727
created_at: 2026-07-27T17:35:00+08:00
owner: AI Hedge Fund Manager
status: approved
decision_type: future_agent_roadmap
impact_scan_status: completed
unresolved_items: 0
---

# Production Trading Agent延後實作並納入Roadmap

## 決定

現階段不建立或啟用Production Trading Agent，將其登錄為`pending_future_planning`。

現行盤前、盤中、盤後Recurring Automation繼續共同執行Experimental Paper交易日流程。本決定不增加Agent、排程、模型、投資權、風控權、券商權限或Live權限。

## 未來定位

Production Trading Agent未來只負責交易日生命週期協調、狀態恢復、異常處理與跨Agent交接，不取代Market、Portfolio、Risk、Execution、Broker、Review或Memory的專業角色與權限邊界。

## 重新評估觸發條件

- 完成至少一次Paper完整交易生命週期。
- 完成至少一次拒單、斷線、重啟或部位不一致的恢復演練。
- 證明可由Repository Evidence及Broker Snapshot恢復，不依賴舊對話。
- 證明不會與現行Recurring Automation重複執行。

不設定固定等待天數或交易筆數；證據完成後才進入詳細設計，實作與啟用仍須另行取得人類批准。

## 決策影響掃描

- 初次掃描：`workspace/decision-impact-scans/production-trading-agent-deferred-roadmap-20260727-initial.yaml`
- 完成重掃：`workspace/decision-impact-scans/production-trading-agent-deferred-roadmap-20260727-final.yaml`
- 同步結果：Roadmap、Decision、YAML／JSON解析及Repository Audit均已完成。
- 現行Agent、Workflow、Tool、Context、Automation、Risk、Broker與Live Gate不需修改。
- 未處理項目：0。
