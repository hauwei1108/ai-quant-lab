---
decision_schema_version: 1
decision_id: bounded-qualification-artifact-export-20260815
created_at: 2026-08-15T16:00:00+08:00
owner: AI Hedge Fund Manager
status: approved_for_release_pending_qa
impact_scan_status: completed
unresolved_items: 0
decision_type: external_cli_contract_and_formal_runtime_release
decision_source: 使用者同意建立安全的 AWS Qualification Evidence 取回能力
authority_effect: qualification_evidence_transport_only
investment_decision: false
risk_approval: false
execution_authorization: false
paper_expansion_permitted: false
live_effect: none
---

# Bounded Qualification Artifact Export

## Human Decision

使用者同意補上 AWS Development Qualification Artifact 的安全取回能力，讓已完成的 Backtest 與
Risk Stress 報告能回到本機核對並作為正式 Qualification Evidence。這項決定不降低任何策略標準，
也不直接啟用 Experimental Paper。

## Chosen Interface

- Backtest 只接受正式 `bt-` Run ID，Risk 只接受正式 `stress-` Stress ID。
- 呼叫者不能提供來源檔案路徑；Tool 只會從各自固定的 Qualification Artifact 目錄取回唯一指定 JSON。
- Artifact 以 deterministic gzip 壓縮、base64 編碼及固定大小分段傳回；每段、完整編碼與原始 JSON
  都有 SHA-256，重組後必須完全一致。
- 只讀、不落地 AWS export 副本、不建立臨時公開連結、不增加 GitHub 或 AWS IAM 權限。

## Bounded Impact Scan

- Authority／Capital／Live：不授予投資、Risk、Broker、Execution、Paper 或 Live 權限，不改資金或硬上限。
- Risk／Broker／Reconciliation：只新增 Risk Stress 歷史 JSON 的唯讀傳輸；不改評估、送單、取消或對帳行為。
- CLI／Runtime：Backtest 與 Risk 各新增一個公開唯讀命令；Cloud Tool Runner 仍使用既有 Development-only 白名單。
- Deployment／Rollback：只在明確要求時發布 `main` 的 exact digest；失敗沿用既有停止或回滾流程。
- Secret／Data：不接受任意來源路徑，不輸出秘密或 Capability URL；只允許固定 Qualification 根目錄內的 JSON。

## Acceptance

1. 正確 ID 可分段重組出逐位元相同的原始 JSON，且 SHA-256 相同。
2. 非正式 ID、缺檔、錯誤分段、跨目錄或身分不一致一律拒絕。
3. AWS Development 實際取回至少一份 Backtest 與一份 Risk Stress Artifact 後，才可把 Tool Gap 視為解除。
4. 此能力本身不得改變任何 Strategy lifecycle 或啟用 Experimental Paper／Live。
