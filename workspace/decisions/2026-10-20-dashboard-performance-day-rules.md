# Paper Dashboard 績效的日子怎麼算（Phase 2a）

本決定細化 `workspace/decisions/2026-10-20-dashboard-freqtrade-redesign.md`，適用於 Phase 2a 的績效、權益曲線與交易配對。完整設計見 `workspace/plans/2026-10-20-dashboard-phase-2a-design.md`（第 3 節，以及最後的 Owner questions）。

## Owner 決定（2026-10-20，Claude Code session）

1. **模型帳戶開始記帳前的舊 Paper 日子不算進績效**（Owner 選「不算進績效」）：
   - 這些日子是 `pre_ledger`，不進績效與權益曲線，也不讓之後的日子變成未知。
   - 舊交易仍列在「交易紀錄」與「策略」。
   - 選到含舊日子的期間時，績效標成「部分」，並寫明排除了幾筆。
   - Live 的績效顯示 `unavailable`。
2. **缺收盤結算標記的交易日，有證據就算**（Owner 選「有證據就算」）。下列條件同時成立時，該日算已知：
   - 該日最後一筆可信帳本顯示日盤沒有部位，也沒有待處理委託；該日沒有帳本時，看前一筆。
   - 之後還有更晚 cycle 的可信帳本。
   - 該日的結算期限（13:45 加 75 分鐘）已過。
   - 該日沒有其他程式的交易證據。

   符合時：當天沒有帳本就算 `idle_flat`（淨損益 0）；有帳本就算 `proven_without_marker`（淨損益是當天的交易）。條件不成立時仍是 UNKNOWN，績效從那天起標「部分」。

## 不變的部分

缺資料不得顯示成 0、空手或平線；上面第 2 點的 0 只在條件全部成立時才出現。只看不操作；不改 `internal/opsruntime`。
