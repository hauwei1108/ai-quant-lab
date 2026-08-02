# RC22 Formal Automation Inspect Registry Binding Tool Gap

- 發現日期：2026-08-03
- release_id：`tmf-paper-rc-20260803-22`
- automation_id：`ai-quant-lab-rc21-qa-runtime`
- 安全狀態：正式 Automation 維持 `PAUSED`；未執行 Runtime、Canary、Paper、Live、Risk、Broker 或交易。
- 證據：`report automation-config-inspect --automation-id ai-quant-lab-rc21-qa-runtime --runtime-status configuration_verified_state_transition_not_required` 回傳 `rejected`、`configuration_verified=false`。
- 精確阻塞：正式 inspect 固定讀取 `tools/REGISTRY.yaml`；RC22 為保留 RC21 Frozen SHA 所建立的 versioned Registry snapshot，故 inspect 回報 `registry_sha256_binding_present=false` 與 `configured_status_matches_registry=false`。
- 處置：RC22 semantic Release 已 Frozen 且 `ops release verify` 通過，但不得宣稱正式 configuration verified；不得回填 Frozen RC22，若要修正 binding 必須另開下一版 Release。
