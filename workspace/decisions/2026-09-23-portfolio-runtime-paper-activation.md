# 新版 Portfolio Runtime 取代日常 Paper 執行核心

Owner 明確要求正式啟用新版 Portfolio Runtime，不再只做一次性 rehearsal。這項決定授權建立新的 Simulation-only Paper Release、exact-image Portfolio Program、日／夜排程與必要的 Broker／Risk／SQLite 接線；Live、實際入金與既有硬風險上限不變。

## 活動範圍

- 日盤每日選擇沿用既有同一份 accepted Decision 與 roster，實際下單、成交確認、持倉、停損、收盤與對帳改由 Portfolio Runtime 處理。
- 日盤名單每個策略 ID 只保留最高的有效版本。本 Release 可納入 A、B 0.1.1、官股支撐反彈及借券費率反彈。
- `tmf-day-price-shock-night-reversal@0.2.0` 使用凍結的日盤衝擊訊號，在正確的 TAIFEX exchange trading date 夜盤執行，並於夜盤終點歸零。
- Portfolio Runtime 保留一個日／夜短期 lane 與一個 multi-day lane；短期 lane 最多一口、multi-day lane 最多一口、全帳戶最多兩口，合計計畫損失不得超過 `min(已確認淨值 × 5%, TWD 12,000)`。
- `tmf-bear-opening-vwap` 的原規則已被研究結論淘汰，Bull 0.3.0 只有一筆完整交易且沒有 Paper authority。兩者不得為了湊足七個名稱而放入活動 Program。Bull 可在未來取得有效 provisional／experimental Paper stage 與正式 Signal 後，沿用同一 multi-day 介面加入，不重做 Portfolio Runtime。

## 單一正式執行介面

- 一份 exact-image Portfolio Program 綁定所有活動策略 Context；演練 Context 與 active Paper Context 互不相容。
- 每日 AI 或人工只負責選擇日盤策略；固定訊號計算、Risk、Broker、停損、持倉日數、收盤、Reconciliation 與重啟復原由程式執行。
- 一個 Portfolio tick timer 依版本化交易日曆派發日盤開倉、每分鐘風險檢查、日盤收尾、夜盤訊號／開倉、夜盤風險檢查及夜盤收尾；不為每個策略建立獨立排程。
- 夜盤的 exchange trading date 必須由 TAIFEX 日曆解析；Friday night 與 Saturday morning 必須屬於下一個交易日。
- canonical SQLite 的 append-only Portfolio ledger 是持倉、已實現損益、待完成委託及 Dashboard 的正式來源；Repository 不保存逐次交易 Evidence。

## 啟用與完成判定

- 發布前停用舊 session／EOD timer，驗證 Simulation 帳戶零委託、零部位、Live stopped，以及新 Release／daily Context／Portfolio Program／exact image 完全一致。
- 新 Release 在 timers 尚未啟用時先完成同 Runtime 無委託 Reconciliation；失敗時回復原 image、Context 與原 timer set。
- 啟用成功只代表 `code_fixed=true`、`control_plane_verified=true` 與 `runtime_started=true`。真實委託、成交、持倉、停損、日盤退出、夜盤退出與跨日完整週期，只有未來實際發生後才能逐項改為 observed；在此之前 `full_cycle_completed=false`。
- 活動 timer set 必須整組 enabled／active；Live container 必須維持 stopped。任何 Broker、Risk、委託、部位或 Reconciliation 終態不明時，保持 Paper 暫停並進入既有 Recovery Gate。
