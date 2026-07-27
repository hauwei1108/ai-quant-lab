---
decision_id: paper-entry-limit-contract-20260725
created_at: 2026-07-25T10:40:00+08:00
owner: AI Hedge Fund Manager
status: approved
decision_type: paper_execution_contract_correction
---

# TMF Experimental Paper 開倉改採明確限價

## 建議

TMF Experimental Paper 盤前開倉由 MKT 改為 LMT。Portfolio Agent 使用最新完整日盤收盤價及當日證據，選擇 Buy 的最高可接受成交價或 Sell 的最低可接受成交價；Risk Tool 以限價、保護停損、點值、口數與成本重新計算預定損失。

## 證據

- 舊 Context 指定 MKT，但 Risk Policy 1.3 的實作只有明確限價能重算進場至停損的預定損失。
- 盤前只有完整日盤資料，尚無即時開盤價；用前一日收盤價冒充 MKT 成交價會低估跳空風險。
- Paper Broker 已支援未觸及限價即到期，不會為追求成交率製造部位。

## 風險與替代方案

- LMT 可能降低成交率，但能保持單筆風險有界且可稽核。
- 若未來完成即時 Quote、盤中 Risk Authorization 與受控 Marketable Limit 契約，可建立新版 Context；不得直接把本決策改回無界 MKT。

## 批准後影響

- 建立 Experimental Paper Context 1.1.0、Paper Broker Policy 1.1.0 與 Protocol 3.0.0。
- 原 Context 與 Protocol 保留為歷史證據。
- 不改變 4,000 元單筆、15,000 元單日及 40,000 元回撤硬上限。
- 不建立任何 Paper 或正式委託。

## 人類決定

使用者已要求完成本次覆盤中應更新與整理的項目；本修正屬既有風險界線內的保守契約對齊。
