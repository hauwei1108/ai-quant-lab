# Paper 候選資料故障隔離

Owner 在 2026-10-06 確認「共用 Regime 資料缺失整體 cash、策略專用資料缺失只排除
該候選、委託／部位／對帳不明仍全局安全處理」後明確要求修復。沿用原日常名單、
策略版本、TX Regime、TMF、Signal／Entry／Exit、硬上限及 Simulation；不購買資料方案、
不移除候選、不新增進場或盤中選策略能力。

既有 frozen DailyStrategy.MarketRoots、DailyCandidate.Eligible／Reason 與 receiving
gate 可沿用。缺口在 producer 遇任何來源失敗就中止、capture 把全部 roots 清空，
以及 worker 重新掛載完整名單。修復鏈為逐來源同步 → hash-bound 失敗集合 →
候選可用性與資料分割驗證 → 可用資料掛載 → 原接收閘門 → canonical 盤中承接。
可用與失敗 roots 完整、互斥且精確屬於 Context；磁碟舊檔不使失敗候選復活。

影響限於 Host 資料準備／掛載、既有 input schema 3 的可選 failed_market_roots、
capture／market-roots CLI、InputSnapshot 校驗與演練回執。Risk、Broker、Order、
Fill、停止／歸零與 Reconciliation 的權限、參數及行為不變；Broker 新風險快照
失敗仍拒絕整筆 capture。原 selector prompt 已限制 eligible=true，不新增 Prompt 規則。

目標回歸涵蓋專用來源拒絕且保留舊檔、另一候選通過真實 receiver、惡意選到失敗
候選／改資格、TX 缺失、資料集合越界／重複／遺漏／漂移、manual、全不可用、盤中
不復活及 Broker 失敗。依有界修復執行獨立檢視與最終 exact Runtime 零委託演練。

新 Host 需配對新 Runtime。發布前保留真正原狀及完整 timer set；成功或失敗均在
同任務完成應有恢復。若新格式已進正式日盤，不得為回舊版刪欄位、改 SHA、覆寫
canonical Evidence 或重做投資決策。控制演練與資料故障隔離成功不代表未來完整
交易週期已觀察；正式觸發、退出與對帳仍按實際 Evidence 判定。
