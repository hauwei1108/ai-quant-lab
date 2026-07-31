---
decision_id: operational-qa-cli-gate-20260731
created_at: 2026-07-31T09:24:16+08:00
owner: AI Hedge Fund Manager
status: implemented
decision_type: tool_contract_and_operational_release_gate
impact_scan_status: completed
unresolved_items: 0
implemented_at: 2026-07-31T10:21:45+08:00
---

# 實作 Operational QA CLI Gate

## 決定

依已批准的Operational QA Agent設計，補上不可繞過的確定性CLI Gate：

- `report`分開封存事前QA Plan與事後QA Decision；
- `ops release freeze`必須綁定事前Plan；
- `ops release activate-canary`必須驗證同一Release、獨立Actor及`canary_entry: passed`；
- Cycle Readiness與Canary必須綁定相同QA Decision；
- `operational_ready`必須另經真實Canary證據及`operational_ready: passed`判定，不再自動升級；
- Audit拒絕缺少、漂移、自我驗收、回填與跨Release證據。

## 權限與安全

- 不改市場、商品、策略、資金、Risk、Broker、Paper範圍或Live權限。
- 實作與測試不得呼叫Risk或Broker，不得建立Paper、Simulation、CA或正式委託。
- 現有RC4缺少事前QA Plan，不得回填；Migration完成後仍保持不可累積新Canary。
- 本次建置者不得為本次變更簽發獨立QA通過；正式Release驗收須由另一個獨立QA執行身分完成。

## 驗證

至少包含正向、缺Plan、篡改、自我驗收、缺Evidence、`failed`／`unknown`、跨Release及既有Release回填拒絕測試，
並執行全量Tool測試、Migration驗證、Report Audit、機密檢查與Git同步。

## 人類批准

AI Hedge Fund Manager於本Thread指示：「照你說的做」。
