# Paper 結果補齊與第二條候選準備

日期：2026-09-09。來源：Owner 在本 Thread 回覆「依照你的建議做」。

完成今天既有模擬交易的可追查結果，並準備
`tmf-sector-relative-sideway-reversal-provisional@0.1.0` 的獨立日盤觀察。
候選就緒且有符合凍結規則的行情與訊號時，才使用唯一日盤 slot；準備期間現有
`tmf-foreign-options-agreement-only@0.1.0` 每日 Paper 繼續。
一次停損不淘汰策略，也不要求額外成功天數才能準備下一條。

本次範圍：

- 保留 Shioaji 已回傳的成交價與數量到既有事件鏈、SQLite 及查詢結果；不改委託、停損或風控決策。
- 既有時間線增加可續讀的分頁，避免 SSM 長度限制丟失後半段。歷史未保存或供應商未提供的價格、費稅仍標示未知；不由委託價或停損門檻補造。
- 增加正式 Broker `simulation-profit-loss` 唯讀命令，以官方 `list_profit_loss` 查詢單日 TMF 模擬成交；`paper-day trade-report` 將去識別回覆追加至 SQLite，不推定策略歸屬或授予交易權限。
- 帳務日期不一致時，另由唯一且日期、契約、開平倉種類吻合的當日委託 `status.deals` 補回成交價；帳務只取請求日期。可確認的毛損益與仍缺乏帳務核對的費稅／淨損益分開保存。
- 驗證候選 AWS 研究、凍結資料與 Signal 引用，修正 Trial 直接相依的輸入、決策及退出接線。凍結交易規則的實質差異必須揭露；不得靜默沿用不相符的版本。
- 候選最多一口、凍結計畫損失 TWD 3,960、硬上限 TWD 4,000、TMF 日盤、Simulation only、每日歸零、Live 關閉。未完成候選的獨立驗證與同 Runtime 演練前不啟用候選。
- 計畫維護先記錄原固定 Paper 狀態，同任務恢復原批准排程；未來尚未發生的交易週期不得宣稱完成。
- 部署前已重現 `safe-close` 在14:00後被日盤時窗拒絕。失敗安全／人工安全收尾不再受日盤排程截止限制；只保留既有取消、Close、零部位與對帳能力及所有 Broker／Risk 身分檢查。一般排程的時間限制不變，缺少活動 Context 仍不能宣稱正式執行完成。
- 暫停後恢復同一已批准Canary時，重新驗證Release、同一Entry與Context雜湊及未到期租約；恢復失敗保持暫停，不退役原有批准。只有當次從Draft新啟用的Canary才適用啟用失敗退役。退役版本仍不可恢復；跨日恢復不延長Entry或Context期限。

受影響鏈：Broker 成交資料 → 事件鏈／SQLite → 查詢／Dashboard；候選資料 →
固定 Signal → Context／決策 → Risk／Broker → 停損／歸零／對帳 → 原排程延續。
驗證集中在這些相依項目及失敗恢復，不加入夜盤、多日持倉、多策略同時曝險或 Live。
新候選的正式啟用仍須完成現行 Operational Release；本文件本身不授予 Runtime 交易能力。
