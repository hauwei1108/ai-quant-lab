---
gap_id: night-automation-requalification-propagation-blocked-20260728
created_at: 2026-07-28T09:32:00+08:00
reported_by: Governance Agent
workflow: workflows/governance/decision-impact-scan.md
step: 夜盤Engine重新驗證後同步五個Codex Automation綁定
status: open
severity: blocking_new_risk_for_night_strategy
---

# 夜盤重新驗證資格尚未傳播至Codex Automation

## 已完成

- Engine 1.20.1的五個歷史情境已重現，且Signal的05:00後零部位語意已驗證。
- 新Qualification、Protocol、Context與Strategy State已建立並完成Repository內雜湊綁定。
- 夜盤Workflow與Tool Registry已指向新版要求。

## 未完成

下列Automation持久化設定仍綁定Context 1.0.0與Protocol 1.0.0：

- `ai-quant-lab-tmf-experimental-paper-4`：14:15盤前團隊
- `ai-quant-lab-tmf-experimental-paper-5`：15:00進場狀態閘門
- `ai-quant-lab-tmf-experimental-paper-3`：有曝險監控
- `ai-quant-lab-tmf-experimental-paper-6`：04:55強制歸零
- `ai-quant-lab-tmf-experimental-paper-7`：05:10收盤檢討

正式`automation_update`呼叫回傳`No handler registered for tool`。依治理規則不得直接修改`automation.toml`，Computer Use規範也禁止自動操作Codex應用程式本身。

## 安全效果

- 新增夜盤風險維持阻擋。
- Automation讀取新版Workflow時會遇到明確版本不一致，必須fail-closed。
- 04:55取消、停損、強制歸零等降低風險動作不得因本缺口被阻止。
- 既有歷史與前瞻Observation不作廢，也不重設Paper起點。

## 關閉條件

1. Codex Automation Tool Handler恢復。
2. 五個Automation全部綁定：
   - Context `workspace/context/experimental-paper-tmf-night-1.1.0.yaml`
   - Context SHA-256 `a8d757eb7c44518305007fb294b1dc533fd6275c494369734130744beafc43fd`
   - Protocol `workspace/observations/protocols/tmf-night-price-shock-experimental-paper-v2.yaml`
   - Protocol SHA-256 `827fbcd5ab2e1d7b24a0f1864ffc6bb4ce2222b79ab7ef707210f01e3b915002`
   - Engine Fingerprint `9b6f2bff6bb923c7b56d0b21eb7b58853ae17e0bccd0e28374831ce346f756d3`
3. 重新讀取實際Automation設定並更新Registry的實際SHA-256。
4. 執行決策影響重掃、相關測試及Audit，未處理項目為零。
