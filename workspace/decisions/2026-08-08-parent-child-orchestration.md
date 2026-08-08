---
decision_schema_version: 1
decision_id: parent-child-orchestration-20260808
created_at: 2026-08-08T16:50:46+08:00
owner: AI Hedge Fund Manager
status: approved
decision_type: platform_agent_orchestration
impact_scan_status: completed
unresolved_items: 0
decision_source: 使用者明確要求「子 Thread應在完成任務後回報父 Thread，且父 Thread可以同時派出多個任務讓子 Thread們執行」
exact_human_choices:
  - 子 Agent進入complete、blocked或needs_scope_change終態後，必須把狀態與摘要回傳父 Thread。
  - Repository Handoff仍是正式、可稽核的完成證據；聊天回傳不能取代Handoff與父Thread驗證。
  - 父 Thread可同時fan-out多個相互獨立的子任務，並由父Thread統一fan-in。
  - 只有依賴已滿足、write set不重疊且不共享Contract、Registry或Template的任務可平行執行。
authority_effect: none
investment_decision: false
risk_approval: false
execution_authorization: false
paper_expansion_permitted: false
live_effect: none
---

# 父 Thread／子 Agent Orchestration Decision

## Fact

- 本輪Windows Codex Surface已實際暴露原生`spawn_agent`、`wait_agent`、`send_input`與`close_agent`能力；兩個原生Subagent均在終態後把結果回傳本父Thread。
- 原生Subagent會由Codex協調等待與結果收斂，並在主Thread收到終態通知。
- `codex_app.create_thread`建立的是Standalone Thread；本輪另有`read_thread`與`send_message_to_thread`，但不能推定每個Surface都會自動把Standalone Thread終態callback父Thread。
- 既有Workflow要求Repository Handoff與父Thread驗證，但未固定Parent Report、fan-out preflight與fan-in完成條件。

## Human Decision

1. 同一父任務內的可分解工作，優先使用Native Subagent；終態回傳由原生Subagent return／notification完成。
2. Standalone Thread保留給跨Host、跨Project、長時間獨立或需要不同Surface的工作；必須由子Thread訊息回報，或由父Thread polling後明確acknowledge。
3. 無論採哪種Thread，Repository Handoff都是正式證據；Parent Report只負責通知與摘要。
4. 父Thread可fan-out，但每個Frozen Plan必須明列依賴、write set、共享資源、批次ID及該批次最大平行數。
5. 任一依賴未完成、write set前綴重疊、共享Contract／Registry／Template未鎖定或Connector無法回報時，該任務不得進入平行執行。
6. 只有父Thread可以fan-in並宣告整批完成；任何單一子Agent不得替整批驗收。

## Canonical Terms

- `Native Subagent`：由父Thread透過原生多Agent控制面建立、其終態結果自動回到父Thread的Agent Thread。
- `Standalone Thread`：由Codex App控制面獨立建立、需要明確訊息回報或父Thread polling的Thread。
- `Parent Report`：子任務終態的狀態與摘要通知；不是Repository Handoff，也不是驗收。
- `Fan-out Batch`：同一Frozen Plan下可安全並行的一組子任務。
- `Fan-in Verification`：父Thread等待全部終態、重新讀取Handoff並執行聚合驗證的唯一完成Gate。

## Concurrency Boundary

本Decision不固定全域數字，也不修改使用者Codex設定。每個Frozen Plan必須記錄`max_parallel_children`及來源；本次查核批次明確為2個唯讀子任務。寫入型任務預設序列，只有write set與共享資源檢查通過時才可平行。

## Limits

本Decision不修改Automation、Paper、Live、Risk、Broker、投資Model Routing或交易狀態，也不授權子Agent自行建立投資決定。原生Subagent的聊天回傳與Standalone Thread狀態均不得冒充測試、Handoff、Audit或父Thread驗收。

## Source Evidence

- Codex Manual的Multi-agent operations說明原生Subagent可平行執行，主Thread會收集結果。
- 本輪Native Subagent `019fe090-d4bd-7f73-ae93-9d0ec87227a4`與`019fe090-d74a-7961-9951-5e1ab19938e9`均已向父Thread回傳終態摘要。
- 對應Scope：`workspace/governance/operating-scope/platform-parent-child-orchestration-1.0.0.yaml`。
- 初次Impact Scan：`workspace/decision-impact-scans/parent-child-orchestration-20260808-initial.yaml`。
