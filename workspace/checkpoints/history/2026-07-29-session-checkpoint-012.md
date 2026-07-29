---
checkpoint_schema_version: 1
checkpoint_id: session-checkpoint-20260729-012
created_at: 2026-07-29T21:54:00+08:00
created_by: Governance Review Agent
status: completed
authority_effect: none
investment_decision: false
risk_approval: false
execution_authorization: false
---

# Session Checkpoint

## 目前階段

TMF Agent-Driven Investment Platform 維持 Paper／離線驗證階段。平台 Scope 已確認日盤、
夜盤與跨午夜均為必要能力；本階段新增的 Session 範圍完整性 Gate 已防止單一 Task Context
或日盤資料靜默縮減該範圍。

## 活動事實來源

- Operating Scope：`workspace/governance/operating-scope/ai-quant-lab-tmf-paper-1.0.0.yaml`，SHA-256 `594424cf4c20cf7251c08e05cfc4d43cea84ca94fce7df1eaa35a215e2fc73e7`。
- 已批准 Decision：`workspace/decisions/2026-07-29-no-silent-session-narrowing-gate.md`，SHA-256 `374a45e2a390a1f32165ad5ed1c287285ed187a224d3f5d1f38d7129460dd719`。
- 最終影響掃描：`workspace/decision-impact-scans/2026-07-29-no-silent-session-narrowing-gate-final.yaml`，SHA-256 `55898fa9780a78217580932f4b5148b15af48b5387e65f7fe6e8224c3c85414b`。
- 新規則：`rules/session-scope-integrity.md`，SHA-256 `ee55df70cd2903fb3e8d2b92de7866ca2b21eda2a3eaaf7f077551ea6d8f88e7`。
- 新 Workflow：`workflows/governance/session-coverage-gate.md`，SHA-256 `ee234708a18d5f8d9e5fbc2c6413b9c6d264596846086af00917d1efefb2c67f`。

## 本階段已完成

- 建立「Scope 不可由單一日盤／夜盤 Context 縮減」的硬性規則、覆蓋矩陣與 omission check。
- Research、Backtest Coverage、Strategy Register 對夜盤／跨 Session Candidate 採雙層 fail-closed；日盤 Regime 計數不能再充當夜盤資格。
- 292 項完整回歸通過；離線 Operational Preflight 為 `offline_release_ready`，未增加任何風險或交易權限。
- 變更已推送至 `main` commit `9bc654473a50b66009870c7112767446ef932c46`。

## 未完成與阻塞

- 真實的夜盤／跨 Session「訊號 × 執行 × 同一明確契約 × 必要價格」交集 Coverage CLI 尚未建立；見 `workspace/tool-gaps/2026-07-29-research-session-intersection-coverage.md`，SHA-256 `c35f7aeb6a2b8daa6ca1e531e398afedc411721a2e217487fdbb3996b7446f35`。在完成前，該類新 Candidate 正確狀態為 `blocked`。
- Repository Audit 仍有既存舊 Preflight Evidence 雜湊失配與 AI Cost 治理阻塞；本階段未回寫或隱藏歷史 Artifact。

## 待人類決定

- 目前無立即待決事項。
- 未來若要允許部位跨越 05:00 至下一日盤開盤的閉市區間，必須先由基金經理人明確變更 Scope；現行 Scope 仍為 `closed_interval_position: forbidden`。

## 下一步

- 維持現行日盤／夜盤 Session 內歸零與 Risk Tool Gate。
- 只有在明確要求後，才開始版本化 Session-aware Coverage CLI 的設計與實作；不得以現有日盤 Coverage 繞過。

## 不變的安全邊界

- Live 關閉；Broker Tool 是唯一券商出口；Risk Tool 拒絕不可覆寫。
- 不建立或讀取 `.env`，也不將憑證寫入 Repository。
- 本 Checkpoint 不暫停 Automation、不變更排程、不改變持倉、委託、資金、Risk 或 Agent 權限。
