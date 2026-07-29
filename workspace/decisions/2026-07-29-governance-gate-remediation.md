---
decision_id: governance-gate-remediation-20260729
created_at: 2026-07-29T09:24:00+08:00
owner: AI Hedge Fund Manager
status: approved
decision_type: 平台與治理閘門修復
impact_scan_status: completed
unresolved_items: 0
---

# Paper 風控契約與治理生命週期修復

## 決定

依人類指示修復下列已確認缺口：

1. 日內、當日歸零策略的 Portfolio Proposal 必須以Context與策略資格可驗證地封裝`overnight_position: false`與`weekend_position: false`，交由既有Risk Tool判定。
2. Report CLI必須能辨識一個或多個有效`supersedes`關係，並以既有不可變Tool Gap Resolution輸出機器可辨識的有效狀態。
3. Broker夜盤04:55測試固定委託與行情的時鐘，保留正式時序拒絕契約。

## 不變邊界

不得改寫2026-07-29已被Risk拒絕的Proposal、不得補送今日Paper委託、不得放寬Risk Policy、不得變更策略／資金／口數／Live權限，也不得將外部費率或真實盤中曝險演練假裝為已完成。

## 決策影響掃描

- 初始掃描：`workspace/decision-impact-scans/governance-gate-remediation-20260729-initial.yaml`
- 最終掃描：`workspace/decision-impact-scans/governance-gate-remediation-20260729-final.yaml`
- 未處理項目：0

## 已完成同步與驗證

- Portfolio CLI僅在Context與相同策略ID／版本明確要求日終歸零時，才為開倉Proposal帶入可驗證的非隔夜、非週末資格；其他情況保留給Risk Tool失敗關閉。
- Report CLI已支援一對多`supersedes`，並以原始Tool Gap路徑與SHA-256驗證Resolution的有效生命週期；舊有被取代的blocked Decision不再列為活動項目。
- Broker夜盤04:55回歸測試改用固定且正確的委託建立時間；正式Broker時間先後拒絕契約未變更。
- 已建立兩份雜湊綁定的Tool Gap Resolution；沒有改寫任何既有Proposal、Risk Decision或Tool Gap原文。
- 全套8個Tool測試共252項通過；`report audit --cycle 2026-07-29`通過1609項檢查、0個blocking failure，另有4個既存歷史完整性缺口。

## 範圍外仍存在的獨立前置條件

永豐費率證據、真實盤中Paper生命週期證據與首次Live人類批准等前置條件仍保持原有未完成狀態；本次不變更Live權限、資金、策略、Risk Policy或排程。

## 人類決定

使用者於2026-07-29明確要求「那都修」。
