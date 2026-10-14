# Paper 盤外批次驗證

狀態：Owner 已批准實作，並於 2026-10-14 在同一私人 Thread 明確要求「我是要你部署」，授權發布此版本及執行 AWS 無委託驗證。

來源：Owner 要求解決「每日 Paper 才發現一個錯誤，修好隔日又卡住」，已確認三層方案後於本任務明確要求「幫我實作」。

部署沿用已批准的 Broker 查詢修復與批次驗證版本，發布 exact Runtime image 及同 Source 的 Host 控制程式包。Host 變更只透過已檢查的 CloudFormation change set；Runtime 使用既有 GitHub OIDC／SSM 正式入口。維持原策略、Program、商品、Session、口數、硬損失上限及 Live 關閉，不解除既有交易安全暫停。若操作前交易排程原已啟用，計畫性暫停須於同任務恢復原批准範圍；原已暫停則保持暫停。失敗依既有 exact-digest rollback／Recovery Gate 處理，不盲目重送委託或啟用排程。

## 選擇與完成標準

沿用現有 Portfolio caller、Risk、Broker CLI／Snapshot worker、SQLite 與盤前／盤中隔離演練。新增一個批次入口，讓壓縮時鐘下的完整日盤與故障情境、Linux Host 排程／安全流程及真實相依檢查能分層執行並彙整。獨立組別失敗不掩蓋其他結果；相依項目缺失標記 not_run，不能假通過。

不另建交易模擬引擎或另一套 Release／QA 狀態機。合成 SDK 只替換外部傳輸，實際執行現有 CLI、Risk 授權、委託確認、對帳及 ledger。既有部分進場測試由完整 lifecycle 取代。編譯測試放入既有 Runtime，建置驗證使用無網路／唯讀／無正式 volumes 的同 image container。

選擇沿用正式白名單 agent-paper-rehearse，增加綁定 exact image digest 的 portfolio-validation 子入口；不用任意 Shell 或新 AWS API。真實檢查要求排程／服務原已暫停、Live stopped，核對 Host Broker 實際 PID 及 container。 retained Context 只供隔離輸入演練，不授予交易權限。批次不自動暫停、恢復或部署。

## 有界影響

- Scope：scripts/check-paper.py、cmd/quant-cloud-runtime 測試、Broker 合成 transport fixture、Host rehearse dispatcher、Runtime build 及三個驗證 workflow。
- 安全：不改策略、商品、口數、Risk 上限、Broker 正式出口或 Live。AWS Snapshot 是唯讀 check-orders；輸入接收只在既有隔離路徑／SQLite。
- 狀態：新增私有 nonce Snapshot 與 QA 暫存目錄，結束清理。盤前實際 Handoff 通過後，只在私有 SQLite 保存已接受 bytes、人工選擇及所引用的既有資格觀察，供盤中沿用正常 capture／receiver；私有庫沒有 Release、Cycle 或排程權限。正式 SQLite 及已接受的 Decision 不更新；無資料 migration。
- 失敗：捕捉／接收必須顯式傳回非零，避免 Bash conditional caller 吞失敗；盤前保留輸出至盤中完成，獨立失敗以群組回報。模型 fallback 不冒充模型服務已觀察。
- 證據：離線回放、真實唯讀相依及正式交易週期分開；完整成交／平倉回放是 synthetic，full_cycle_completed 固定 false。
- 驗證：目標 Go／Python 回歸、Linux native binary、Host function harness、獨立安全檢視及 CI。無現場部署或交易日觀察不能宣稱 operational release 完成。

替代方案是繼續等下一交易日逐項修復，會保留目前的串行瓶頸；全面改寫交易引擎則增加不必要的行為風險。採用現有能力加批次接線，未涵蓋的真實服務時段、券商非確定性與實際 Scheduler／委託／成交仍須在已批准 Paper 中觀察。
