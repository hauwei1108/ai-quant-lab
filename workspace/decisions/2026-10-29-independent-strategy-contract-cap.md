---
decision_schema_version: 1
decision_id: independent-strategy-contract-cap-20261029
date: 2026-10-29
owner: Repository Owner
status: approved_for_implementation_disabled_until_release
decision_source: On 2026-10-29 the Owner wrote "硬上限是 1 口 這是可以解除的" in the project thread and approved workspace/plans/2026-10-29-independent-strategy-portfolio.md by merging PR #175; the values below take effect when the Owner merges this file.
authority_effect: raises_paper_contract_cap_only
investment_decision: false
risk_approval: true
execution_authorization: false
live_effect: none
---

# Paper 口數與每日計畫損失上限（每策略獨立交易）

## Owner 決定（2026-10-29）

適用範圍：TMF 日盤 Paper（模擬帳戶），`workspace/plans/2026-10-29-independent-strategy-portfolio.md` 的架構。Live 不受本決定影響，仍為關閉。

| 項目 | 原值 | 新值 | 說明 |
| --- | --- | --- | --- |
| `maximum_total_contracts`（帳戶日盤總口數） | 1 | **4** | 等於目前名單策略數；每個策略最多 1 口。名單增減時本值不自動跟著變，要另立 Decision |
| 每個策略 `maximum_planned_loss_twd` | 4000 | 4000 | 不變，仍由各策略版本凍結 |
| `maximum_total_planned_loss_twd`（帳戶日盤總計畫損失） | 4000 | **16000** | = 4 × 4000；仍受 `multidaypaper.AggregateLossLimitTWD`（已驗證權益 ÷ 20，再截到絕對上限）截斷，兩者取小 |
| `rules/tmf-multi-day-paper` `maximum_day_contracts` / `maximum_account_contracts` | 1 / 2 | 4 / 5 | 多日 lane 仍最多 1 口 |
| Risk Tool `max_contracts_per_order` | 1 | 4 | 一張差額委託最多 4 口 |

## 不變的保護

- Risk 拒絕不可覆寫；Broker Tool 仍是唯一券商出口；13:43 歸零、13:44 獨立安全、對帳規則不變。
- 每個策略各自的停損距離與 4000 元計畫損失不放寬。
- 帳戶只持淨部位；互抵的策略不產生委託。

## 生效方式

Runtime 以本檔的 SHA-256 綁定 Context（`decision_sha256`），不符就拒絕啟動。本檔合併後才算 Owner 核准；在新架構 Release 之前主機行為不變。

## 回退

另立 Decision 把 `maximum_total_contracts` 改回 1，Release 一次。
