---
decision_id: operational-qa-agent-20260731
created_at: 2026-07-31T09:00:06+08:00
owner: AI Hedge Fund Manager
status: approved
decision_type: agent_team_and_operational_release_gate
impact_scan_status: completed
unresolved_items: 0
---

# 新增 Operational QA Agent

## 建議

新增獨立的 Operational QA Agent，負責版本化測試計畫、正式 Automation 執行環境冒煙測試、故障注入、告警備援、日盤／夜盤／跨午夜 E2E、回歸測試及 Release 放行判定。

## 證據

- 2026-07-31 日盤盤前主排程與重試均在正式 Automation 執行環境因唯讀權限失敗。
- RC4 Preflight 僅為 `configuration_verified_scheduler_execution_unverified`，未驗證相同排程身分能寫入 Runtime。
- Runtime、Incident Outbox 與 Gmail 告警共用寫入失敗點，且 Watchdog 無法偵測 Cycle 尚未建立。

## 風險與替代方案

- 不新增 QA Agent：持續由建置者自行宣告完成，容易重複把離線、設定與真實 Runtime 證據混用。
- 新增但不獨立：只能增加文件，不能降低自我驗收偏誤。
- 採用獨立 QA Agent：增加 Release 前一次高推理驗收成本，但只在版本、修復與回歸 Gate 執行，不進入盤中持續輪詢。

## 批准後影響

- 新增 `agents/operational-qa/` 與專屬 Skill。
- 新增版本化 QA Test Plan 模板與治理 Workflow。
- 更新 Operational Preflight、Release 與 Runtime Cycle SOP。
- 新增獨立模型路由與成本保護；不得因成本降級。
- 不修改市場、商品、策略、資金、Risk、Broker、Paper 或 Live 權限。
- 現有 RC4 不得用本次新增角色回填或補造 QA 證據；後續 Release 才能綁定完整 QA Gate。

## 決策影響掃描

- 掃描紀錄：`workspace/decision-impact-scans/operational-qa-agent-20260731-initial.yaml`
- 固定點重掃：`workspace/decision-impact-scans/operational-qa-agent-20260731-final.yaml`
- 需要同步：Agent、Skill、Workflow、Template、模型路由、成本政策、Release Gate、測試與 Audit。
- 不需要修改及理由：策略、Context、Risk、Broker 與 Automation 排程不因新增 QA 角色改變。
- 受影響雜湊與Automation：活動 Model Routing／AI Cost Selector；現有 Frozen Release 不原地修改。
- 測試與Audit：Skill validator、YAML／Markdown、政策 Selector SHA、全量 Tool 測試、`report audit`。
- 第二次掃描結果：全部影響面已同步；發現的CLI機械式Gate缺口已建立Blocking Tool Gap並禁止新Canary，
  不以文字冒充已實作能力。
- 未處理傳播項目：0。

## 已知Blocking Tool Gap

`workspace/tool-gaps/2026-07-31-operational-qa-release-gate-cli-enforcement.md`

這不阻止新增QA Agent及其執行測試規劃、證據審查與拒絕判定；但在Tool Gap解決前，
不允許新的Canary，也不得將現有RC4回填為QA通過。

## 人類決定

AI Hedge Fund Manager 於本 Thread 明確指示：「先幫我新增這個agent」。
