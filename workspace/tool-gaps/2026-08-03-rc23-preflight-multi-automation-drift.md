# RC23 Preflight Multi-Automation Drift Tool Gap

- 發現日期：2026-08-03
- 目標 Release：`tmf-paper-rc-20260803-23`
- 安全狀態：所有已觀察 Automation 維持 `PAUSED`；未執行 Runtime、Canary、Paper、Live、Risk、Broker 或交易。
- paper-5：主 Registry 與本機 canonical config 均為 `e24e2856ec288e3d6872970ed5a9ca4dd2586000152af70af2b29a72b45d1688`；原始 scenarios 固定歷史 SHA `35c02a1f…`，RC23 專用 snapshot replay 已通過。
- 新阻塞：正式 Preflight Builder 隨後回傳 `automation_config_drift`：`ai-quant-lab-tmf-experimental-paper-6`。
- 正式 inspect：[automation-control-plane-0ac335042613e53d6d6f.json](<C:\repos\AI Quant Lab\workspace\automation\control-plane\2026-08-03\automation-control-plane-0ac335042613e53d6d6f.json>)，SHA `d6d4601b9e6857df6da6e8c5e60bc5924fd906d16214a9951aeb8509e3a49d15`。
- 精確差異：local definition `c2025a80…` 對 Registry `2a75724b…`；local config `0ca7c82d…` 對 Registry `0a1f1d91…`；Registry 期待 `ACTIVE`，本機為 `PAUSED`。
- 處置：paper-6 不在本次唯一批准的 paper-5 修正範圍；不得用 Handler 強制 ACTIVE、不得修改主 Registry、不得以 scenario snapshot 繞過正式 canonical drift。RC23 維持未建立 Frozen Release。
