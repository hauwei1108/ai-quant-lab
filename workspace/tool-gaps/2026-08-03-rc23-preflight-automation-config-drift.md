# RC23 Preflight Automation Config Drift Tool Gap

- 發現日期：2026-08-03
- 目標 Release：`tmf-paper-rc-20260803-23`
- 安全狀態：`ai-quant-lab-rc21-qa-runtime` 已由正式 Handler 更新並維持 `PAUSED`；未執行 Runtime、Canary、Paper、Live、Risk、Broker 或交易。
- 正式命令：`python tools/ops/bin/ops.py preflight build --release-id tmf-paper-rc-20260803-23 ...`
- 精確錯誤：`automation_config_drift`；`Automation設定漂移：ai-quant-lab-tmf-experimental-paper-5`。
- 獨立重現：`python tools/ops/bin/ops.py replay cycle --scenario workspace/release-preflight/scenarios/context_and_strategy_identity.yaml` 同樣回傳 `automation_config_drift`。
- 影響：RC23 尚未安全建立新的完整 Builder Preflight，因此不得建立 RC23 Frozen Release、不得以 RC22 trace 冒充 RC23、不得宣稱 QA／audit／operational_ready。
- 處置：保留已建立的 RC23 Contract、Prompt、Definition、candidate bundle、Registry snapshot 與 Decision；維持 PAUSED，待處理該既有 drift 後再由新 Release 繼續。
