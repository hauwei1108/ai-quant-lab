# Paper 資料失敗不得拖停隔日

Owner 於 2026-10-05 要求解決 Paper 連日錯誤，並明確指定前一天的失敗不得影響隔日 Paper。
本次沿用原 Portfolio Release、活動 Context／Program、策略、商品、Session、exact image、
Broker 與風險硬上限；沒有補送錯過的進場、重選當日策略或 Live 權限。

資料不足、訊號準備或選擇失敗且尚未產生曝險時，當次維持現金，下一個交易日照常再試。
委託、部位、取消、停損、歸零、對帳或安全 Gate 仍不明時，必須繼續暫停；不得因跨日
自動清除 Gate 或覆寫原安全結果。

本次必要變更限 Host 夜盤輸入 Caller：CLI 錯誤輸出不能因檔案存在被當成完整行情。
快取須符合成功、來源、日期、商品與隔離契約；正式進場不能使用 historical rehearsal
快取。完整 bars／hash 檢查沿用 Backtest reader，損壞快取最多刷新一次。失敗 request
自己產生的錯誤／半成品資料檔清除，正式 SQLite 原始失敗紀錄永久保留。

只有在尚未寫正式 Signal、Risk Authorization 或呼叫 open 的資料準備失敗位置，才允許
重新證明 cash：原 binding、Live stopped、完整 Portfolio timers、其他服務狀態穩定；
canonical reconcile 成功且 ledger 無曝險／pending；全新 nonce Simulation snapshot
驗證零部位、零活動掛單與零未知委託。沿用 tick mutex 與短暫 safety mutex，不能阻塞
安全歸零，也不在此分流啟停 timers。任一證據不成立，走原 failure-safety。

受影響鏈：Market request／cache → Backtest reader／Signal 準備 → cash proof →
service Result → 原後續排程。通用 failure-safety、Risk、Broker 交易與退出規則保持原契約。
恢復前按既有有界修復分流執行目標回歸、獨立檢視、同 Runtime 零委託演練及全新安全查核。
Source 發布與原排程恢復不代表完整交易日、委託、成交或收盤已觀察。
