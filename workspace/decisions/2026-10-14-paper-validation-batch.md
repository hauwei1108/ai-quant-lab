# Paper 盤外批次驗證

狀態：Owner 已批准實作，並於 2026-10-14 在同一私人 Thread 明確要求「我是要你部署」，授權發布此版本及執行 AWS 無委託驗證。

來源：Owner 要求解決「每日 Paper 才發現一個錯誤，修好隔日又卡住」，已確認三層方案後於本任務明確要求「幫我實作」。

部署沿用已批准的 Broker 查詢修復與批次驗證版本，發布 exact Runtime image 及同 Source 的 Host 控制程式包。Host 變更只透過已檢查的 CloudFormation change set；Runtime 使用既有 GitHub OIDC／SSM 正式入口。維持原策略、Program、商品、Session、口數、硬損失上限及 Live 關閉，不解除既有交易安全暫停。若操作前交易排程原已啟用，計畫性暫停須於同任務恢復原批准範圍；原已暫停則保持暫停。失敗依既有 exact-digest rollback／Recovery Gate 處理，不盲目重送委託或啟用排程。

Owner 隨後明確選擇「維持暫停，部署並驗證」。既有 migration 只支援切版後啟用，因此授權在同流程增加 `paused-validation-YYYY-MM-DD` 模式：要求交易排程原已完全暫停、真實零部位／零活動及未知委託、來源範圍不變；以既有接收與准入安裝新版本 Context／Program，從不啟用交易 timers，並保留原 Review timer 狀態。Pending 與冪等比對須包含此模式，不能把一般啟用收據當成暫停部署成功。

Owner 另外批准「改用 Debian 13，修好後部署」，處理 Amazon Linux 尚待供應商修補的 OpenSSL／pip 依賴。只將 container 的 Python 3.14.7 系統層換成官方、釘住 digest 的 Debian 13 Python image；EC2、Host Broker Python／wheelhouse、ARM64、Go、策略與風險權限不變。簽章套件須包含 Debian 的 OpenSSL 修補版本，Runtime 移除僅供建置使用的 pip／bootstrap wheel；每次發布重新取得系統安全更新，仍要求 ECR Critical／High 都為零，再執行同 image 的研究依賴、生命週期與零委託驗證。參考：[Amazon Linux](https://explore.alas.aws.amazon.com/CVE-2026-84782.html)、[Debian 修補](https://security-tracker.debian.org/tracker/CVE-2026-84782)。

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
