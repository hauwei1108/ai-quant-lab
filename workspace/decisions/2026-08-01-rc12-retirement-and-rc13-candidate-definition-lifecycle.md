---
decision_id: rc12-retirement-and-rc13-candidate-definition-lifecycle-20260801
created_at: 2026-08-01T14:53:05+08:00
owner: AI Hedge Fund Manager / Release Manager
status: approved_in_progress
decision_type: operational_release_preflight_identity_lifecycle
impact_scan_status: in_progress
unresolved_items: 5
---

# RC12 退役，改由 RC13 使用版本化候選 Automation Definition 完成離線 Preflight

## 決定

`tmf-paper-rc-20260801-12` 已因新 Release Scenario 派生必須先修改正式 Automation
Prompt 的錯誤生命週期而退役，不修改、不重用其 Release ID。既有 GitHub Issue #2 已完成
去重與重現證據同步，不另開重複 Issue。

建立全新 `tmf-paper-rc-20260801-13`。RC13 使用版本化候選 Automation Definition Bundle：

1. 既有正式 Automation 只作為來源，在記憶體內確定性地將 RC9 Prompt Release 片段替換為
   RC13；不寫回正式設定，也不保存 Prompt 原文。
2. 新 Operational QA Automation 由版本化 Prompt 與 PAUSED、零交易 Definition 建立候選
   身分；舊 RC9 QA Scenario Alias 只能映射到新的 RC13 QA Automation ID。
3. 離線 Scenario 與 Trace 必須明確保存 `candidate_definition_verified: true`、
   `configuration_verified: false`、`runtime_identity_verified: false`，不得冒充正式控制面或
   Runtime Receipt。
4. Builder Preflight 與其原生 Trace 必須在最終 Release Manifest 建立前完成並納入 Binding；
   之後才可建立 draft、凍結獨立 QA Plan，並建立仍為 PAUSED 的正式 QA Automation。

## 安全邊界

- Operating Scope、日盤／夜盤／跨午夜、Paper 資金新台幣 20 萬元與 Risk 限額不變。
- 不啟用 Automation、Canary、Watchdog、Paper 新風險或 Live。
- 不呼叫 Market 投資分析、Portfolio、Risk、Broker、Simulation 或 Live。
- 候選 Definition、離線 Preflight、設定雜湊及 Registry 不構成正式 Scheduler 或 Runtime
  Identity Evidence。
- 獨立 Operational QA 未通過前，RC13 不得宣稱 `operational_ready`。

## 待完成 Gate

1. 完成 Report Operational Preflight 與完整回歸、Secret Scan。
2. 將 Builder Preflight、原生 Trace、候選 Definition 與修復後 Tool 綁入 RC13 Release Manifest。
3. 建立並 Freeze 事前獨立 Operational QA Plan。
4. 在正式控制面建立 PAUSED、零交易 RC13 QA Automation 並取得正式 Runtime Identity Receipt。
5. 完成獨立 Operational QA、Release-scoped Audit、Decision Impact Rescan 與版本控制同步。
