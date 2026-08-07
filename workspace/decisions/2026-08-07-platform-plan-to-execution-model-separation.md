---
decision_id: platform-plan-to-execution-model-separation-20260807
created_at: 2026-08-07T23:06:14+08:00
owner: AI Hedge Fund Manager
status: approved
decision_type: platform_workflow
impact_scan_status: completed
unresolved_items: 0
authority_effect: none
investment_decision: false
risk_approval: false
execution_authorization: false
paper_expansion_permitted: false
live_effect: none
decision_source: 使用者在既有 Workflow 建議後明確要求「幫我實作」
exact_human_instruction: 幫我實作
affected_scope: 平台規劃、子 Thread 執行、Skill、Agent、Plan、Handoff與驗證流程
out_of_scope: 自動建立 Thread 的 Connector、Go migration、Luna Model 註冊、Investment Mandate、Risk、Broker、Paper、Live與Automation權限
implementation_choices:
  - choice_id: planning_thread_model
    selected_option: 主 Thread 由 platform-planner 使用活動 governance_review_agent／gpt-5.6-sol/high 規劃
    decision_status: existing_policy_only
    decision_source: rules/model-routing-policy-1.4.0.yaml
  - choice_id: execution_thread_model
    selected_option: 子 Thread 預設使用已註冊 gpt-5.6-terra/medium
    decision_status: existing_policy_only
    decision_source: rules/model-routing-policy-1.4.0.yaml；本 Workflow 不修改活動 Model Policy
  - choice_id: luna_model_alias
    selected_option: 暫不啟用，記錄為 pending_human_decision
    decision_status: pending_human_decision
    decision_source: Repository 尚未有 Luna 的 Model Policy、Registry與成本路由
---

# Plan–Freeze–Child Execution–Verify Workflow

## 人類決定

使用者要求實作先前提出的 Workflow：由 Sol 在主 Thread 規劃，再由非 Sol 的子 Thread 執行，最後由主 Thread、確定性測試與必要的獨立 QA 驗證。

本次把該流程落成正式 Workflow、Skill、Agent、Plan Template、Execution Handoff Template 與可追溯的 Workflow Plan。主 Thread 的 Sol 輸出只能是 Recommendation；子 Thread 只能執行已凍結的 Execution Envelope。

## Model 邊界

目前活動 Repository 只有 `gpt-5.6-sol` 與 `gpt-5.6-terra` 的可驗證定義。為了讓 Workflow 立即可執行，預設執行 Model 使用現有的 `gpt-5.6-terra`／medium；`Luna` 只保留為未啟用 alias。任何未來啟用 Luna 的行動都必須建立新的 Model Policy／Registry／Cost 路由與 Decision Impact Scan，不得只修改 Thread Prompt。

## 交付物

- `workflows/platform/plan-to-execution-model-separation.md`
- `skills/platform-plan-execution/SKILL.md`
- `agents/platform-planner/AGENT.md`
- `agents/platform-implementation/AGENT.md`
- `workspace/templates/platform-plan.yaml`
- `workspace/templates/platform-execution-handoff.md`
- `workspace/plans/platform-plan-to-execution-model-separation-1.0.0.yaml`
- `workflows/README.md`與`agents/README.md`索引更新

## 不變邊界

- 不修改 Investment Mandate、Operating Scope、Model Routing Policy、AI Cost Policy、Risk、Broker、Paper、Live或Automation設定。
- 不建立或執行自動 Thread 建立 Connector；本 Workflow 要求父／子 Thread ID 可驗證，但不假造 Thread Evidence。
- 不執行 Go migration，不把本次 Workflow 當成 Go、Python、資料庫或 Runtime 的選擇。
- 不改寫歷史 Decision、Handoff、Evidence或Release。

## 決策影響掃描

- 第一次掃描：`workspace/decision-impact-scans/platform-plan-to-execution-model-separation-20260807-initial.yaml`
- 同步後重掃：`workspace/decision-impact-scans/platform-plan-to-execution-model-separation-20260807-rescan.yaml`

## 後續變更

若要正式啟用 Luna、增加自動建立子 Thread、修改 Model Routing Policy，或讓子 Thread 變更 Automation／Paper／Live，必須另建 Scope、Decision、Impact Scan與適用 Release Gate；不得從本 Workflow 默認擴張。
