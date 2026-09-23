# 2026-09-23 TMF Regime v2 直接切換 Paper Selector

Owner 在私人 Codex Thread 明確要求「直接切」，批准將 TX-derived TMF Regime 從
prospective Shadow 升為每日 Paper 盤前 Selector 的活動市場狀態。

- 活動規格為 `rules/market-regime/tmf-daily-2.1.0.yaml`，只使用前一完整 TX 日盤；
  120／60／20／252 視窗、正負 5% 方向門檻及 30%／70% 波動分位維持不變。
- 活動 Selector 為 `paper-selector-2.0.0.json`，SHA-256
  `1ea6109bf16b435c98de6ab263df4af2844dbca9e7416e1e10eaf13b37ef0a86`；Release
  必須將相同 bytes 納入候選、活動掛載與回滾快照。
- 每日 roster、兩個策略版本及各策略自己的 Regime／Signal／資料硬條件維持不變；
  沒有符合策略、TX 資料缺漏、過期或衝突時 cash，盤中不得改選策略。
- 一口、TWD 4,000 計畫損失硬上限、既有成本、停損、13:43 主歸零、13:44
  獨立安全歸零與 Reconciliation 維持不變。
- Simulation only；不改 Risk、Broker、Execution、資金、商品、Session、Automation
  時間或 Live 權限。
- Owner 已知研究只證明 TX 來源覆蓋與標籤穩定性；凍結連續策略比較仍為
  `not_measurable`，因此本變更是有界 Paper canary 決定，不是較高獲利、Qualification
  或 Live 結論。
- 發布必須使用 exact image、Selector SHA 綁定、同 Runtime 零委託 rehearsal、
  deterministic v2.1 audit、失敗回復舊 Selector／映像／Context，並恢復原四個 timers。

受影響鏈：TX Market evidence → v2.1 Regime → 盤前 DailyProposal → 凍結策略硬 Gate
→ Signal／Risk／Broker → 13:43／13:44 歸零與對帳 → SQLite／Operation Log。

這份 Decision 記錄 Owner 的 Paper Selector 選擇，不授予 Live、提高風險上限或跳過
Risk／Broker 拒絕的權限。第一個正式 08:15 決策與完整交易日仍須以 Runtime Evidence
標記 `observed` 或 `not_observed`，不得由 rehearsal 代替。
