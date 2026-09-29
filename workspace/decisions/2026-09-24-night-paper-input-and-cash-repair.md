# 夜盤資料接線、cash 與診斷修復

Owner 在 2026-09-24 夜盤啟動失敗的追查後明確要求「修復」。沿用當日已批准的
立即暫停修復與原 Portfolio Paper 範圍，不補送已錯過的 15:00 進場。

本次維持活動 Program、五個策略與 Risk 上限；Runtime 只修正 Market／Backtest
共用的 KBar 時間正規化並重建 exact image。夜盤仍是
`tmf-day-price-shock-night-reversal@0.2.0`，沒有改變訊號公式、
參數、Regime 或退出規則，Live 保持關閉。

- `market session-evidence` 使用既有 Host Gateway，保留秘密隔離。
- 2026-09-27 的正式 Runtime 診斷證明 Shioaji 本次歷史 KBar 回傳08:46至13:45，缺少
  canonical 08:45 且在13:45多一根，屬 bar 結束 timestamp。Market 必須在 bar 起始與
  bar 結束兩種固定模式中唯一還原成08:45至13:44的 canonical bar 起始時間，不能任意位移。
- 明確近月接受完整300根，或邊界仍存在且只缺一個盤中未成交分鐘的299根；相鄰次月只使用
  同一日盤grid內唯一遞增的實際成交K棒，並沿用近月已唯一確認的timestamp normalization，
  排除同批凌晨夜盤形成的替代映射。重複、越界、兩個以上近月缺口、邊界缺失、雜湊或OHLCV
  不一致仍拒絕；
- 2026-09-28 15:00 不在交易日2026-09-29的正式夜盤窗口；該窗口依版本化 TAIFEX 日曆為
  2026-09-24 15:00至2026-09-25 05:00。`exchange-date`除了解析交易日，也必須驗證目前時間
  實際位於該Session Window；長假期間的錯誤排程觸發回傳`closed_session`，不得進入Reconcile、
  Market、Signal、Risk或Broker。9/28已錯過的委託不補送。
  不把低流動性造成的未成交分鐘誤判為時間映射錯誤，也不允許次月取代明確近月。
  因Regime的`front_series`仍依日成交量選約，稀疏次月只有成交量高於R1近月才拒絕；
  相等與完整次月沿用既有語義，不修改凍結的選約、Regime、Signal或expiry規則。
- 驗證後的 flat 正常 cash；非 flat 才檢查原凍結的進場資格，不能由 cash 取得交易權限。
- Portfolio wrapper 接回日誌上傳；只保存固定階段／白名單錯誤碼及既有 SQLite 去敏鏡像。
  跨午夜／假日事件保留原 exchange trading date，不讓 Host 診斷冒充正式交易 Evidence。
- 同 Runtime 夜盤輸入演練必須全排程暫停、服務閒置、Live stopped、日期與 exact image
  相符；即使輸入符合進場，也停止在驗證結果，不建立訊號、授權、交易 Cycle 或委託。

受影響鏈：完整日盤資料 → 夜盤 Signal → cash／既有進場分流 → failure-safety／日誌。
依既有範圍內有界修復完成目標回歸、獨立檢視、真實零委託資料演練與恢復前券商
零部位／零掛單驗證，再恢復原 timer set。完整夜盤交易週期未實際發生前仍 not_observed。

本次新 Runtime 使用 `paused-night-repair-2026-09-24` 切版，將日期與夜盤演練要求
綁入 pending target。演練須在 timers 啟用前完成；普通維護切版與一般盤中修復不新增
這項資料時間限制。

修復跨日後，夜盤演練可在 timers 仍全數暫停時回看最近七日內的已完成日盤；歷史模式
只驗證相同 image 的資料與 Signal 接線，不建立正式訊號、交易 Cycle、Risk 授權或委託。
若切版日為休市日，日盤 selector／receiver 驗證只在無網路、無秘密、無 Broker 的候選容器
重播最近七日內最新的 canonical accepted input／proposal；原 Regime 維持與原 input 的不可變
market-root 指紋綁定，但不冒充重新完成歷史 Regime shadow。不建立休市日決策或寫回 SQLite。
最近 canonical proposal 若屬舊 Regime 契約，日盤重放明示 `not_observed`；這不取代後續同 image
夜盤資料／Signal 零委託演練，且不授予任何新交易權限。
safe-close 已移除活動 Context 時，新候選只沿用請求明確指定且通過 release／path／SHA-256
綁定驗證的前一候選 Context，不從候選歷史自動選擇，也不恢復 timers。
