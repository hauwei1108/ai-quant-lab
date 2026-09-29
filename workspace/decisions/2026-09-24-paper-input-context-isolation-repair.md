# Paper 資料擷取 Context 隔離修復

Owner 在追查 2026-09-24 盤前與 Portfolio 排程失敗後，明確要求修復。
本次沿用已批准的 Portfolio Paper 策略、日／夜範圍、硬風險上限與 Live 關閉邊界。

每日資料擷取使用獨立 nonce 的短期唯讀 Broker／Market Context，不能建立交易
Authorization 或呼叫 Execution。Portfolio 的交易 Context、身分不可覆寫檢查與
Broker 唯一出口維持原契約；input cleanup 只清本次 Context 及精確暫存路徑。
固定策略的既有 Context 保留契約不變。

受影響鏈為盤前／盤中資料擷取、cash fallback、Portfolio 排程及其安全對帳。
依既有範圍內有界修復分流，完成跨身分回歸、唯讀拒絕、並行清理、Gateway
測試與獨立檢視，再以精確映像及同 Runtime 零委託演練恢復原批准排程。
發布沿用既有原子切版及回滾入口；恢復前核對部位、掛單與對帳。

修復不補送已錯過的日盤進場，不改盤中選策略或晚到決策期限。當日維持 cash，
未實際觀察的委託、成交及完整日／夜週期仍為 not_observed。

發布查核發現今日 Host 更新將 Portfolio 控制程式換回僅支援 daily candidate 的版本。
恢復使用已驗證的 Portfolio Host 程式，並整合今日已批准的 Dashboard WAL 與安全收尾
P&L 變更；只更新 HostControlAssociation 的程式包 SHA，不更改基礎設施、IAM 或排程規則。

Owner 在控制入口因維修窗口拒絕後明確要求「直接切了 今天都失敗了」。批准使用
當日且已安全暫停的修復入口，精確目標為 `paper-portfolio-20260924-r2` 與已掃描映像
`sha256:bdcf21b2c43f0cdc505a57682542f999f59b2ab74008338eddc6136abe084420`。
一般維修窗口不變；本次請求必須綁定當日台北日期，仍需全部 timers 原已暫停、
服務閒置、Live stopped、零部位及零活動／未知委託驗證，才可進入原原子切版流程。
