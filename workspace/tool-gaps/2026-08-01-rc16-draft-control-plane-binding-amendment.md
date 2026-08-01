---
tool_gap_schema_version: 1
tool_gap_id: rc16-draft-control-plane-binding-amendment-20260801
created_at: "2026-08-01T21:49:55.1952123+08:00"
owner: Governance Release Manager Agent
status: unresolved
severity: blocking_operational_qa
release_id: tmf-paper-rc-20260801-16
authority_effect: none
investment_decision: false
risk_approval: false
execution_authorization: false
paper_new_risk_permitted: false
canary_permitted: false
live_effect: none
---

# RC16 Draft 正式控制面綁定無法受控同步

## 已驗證事實

- 正式 `codex_app__automation_update` 已建立 `ai-quant-lab-rc16-qa-runtime`，並已由正式控制面更新為 `PAUSED`。
- 最後去敏設定觀測為
  `workspace/automation/control-plane/2026-08-01/automation-control-plane-7ea33d4fe8020e10b9ec.json`，SHA-256
  `e329d2fc9247764f1bb0723d938bb7df4fab21d14d3cd100c42f14870a787061`；其 `configured_status` 為 `PAUSED`、`new_risk_permitted: false`、`runtime_verified: false`。
- RC16 的 `ops release verify` 在建立前通過，狀態為 `draft`、127 個 Binding 無漂移；Release Manifest 目前仍綁定建立前的
  `tools/REGISTRY.yaml` 雜湊。

## 阻塞

`report automation-config-inspect` 要求 Registry 記錄正式控制面的 `automation_definition_sha256` 與
`automation_config_sha256`，且 Registry 狀態須為 `paused*`，才可得到 `configuration_verified: true`。
目前 RC16 Registry 條目仍是建立前的 `handler_unavailable_failed_closed` 與未建立狀態，因此觀測正確地
回傳 `configuration_verified: false`。

更新 Registry 以反映已建立的正式 Automation 會改變 RC16 已由 `ops release create` 封存的 Binding 指紋。現有
Ops CLI 只提供 `release create|diff|freeze|verify`；同一 `release_id` 的 `release create` 遇到不同 Manifest 或
Fingerprint 會以 `release_conflict` 拒絕，且沒有受控的 Draft Release Binding amendment 命令。

## Fail-closed 效果

- RC16 必須維持 `draft`；不得 Freeze。
- 正式 Automation 維持 `PAUSED`；不得執行 Runtime Smoke。
- `configuration_verified=false`、`runtime_verified=false`；不得宣稱 Scheduler 或 Runtime 已驗證。
- Canary、Watchdog、Paper 新風險與 Live 維持關閉。

## 所需處置

需先取得不擴張投資權限的治理處置：受控的 Draft Release Binding amendment 能力，或明確授權由新 Release
重新綁定已建立且 `PAUSED` 的正式設定。兩者皆不得以直接修改 TOML、修改 Frozen Release 或啟用 Automation 替代。
