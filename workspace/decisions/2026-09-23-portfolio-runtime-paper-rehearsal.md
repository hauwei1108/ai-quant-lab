# Portfolio Runtime Paper Rehearsal

Owner 於 2026-09-23 在今日 Paper 已確認零部位並安全對帳後，選擇直接切換 Paper image，完成新 portfolio Runtime 的同 Runtime 零委託演練，再恢復原本日常 Paper。

本次只新增一個有界控制動作 `paper-portfolio-rehearse`。它要求 Paper timers 已安全暫停，使用 Repository 內 exact Context、新鮮 Signal、唯一 replay cycle、私有 Broker／Market Context與空白隔離 SQLite；Go Runtime 與 Host Gateway 都禁止送單。成功條件固定為 `prepared_no_submit`、`broker_order_created=false`、`transaction_authority=false`、`pending_order=false`、零持倉與 `live_effect=none`。

本次不啟用 B、夜盤、跨日策略或新 Scheduler，不提高口數或損失上限，不修改 Live。Paper image 切換與 rehearsal 完成後，必須透過既有 daily migration 恢復 `paper-daily-regime-shadow-20260923-r1` 的 Context、原 image 與四個 timers；任何失敗保持安全暫停並禁止新風險。
