---
decision_schema_version: 1
decision_id: portfolio-paper-recovery-compatibility-20261001
created_at: 2026-10-01T20:07:58+08:00
owner: AI Hedge Fund Manager
status: approved_in_implementation
impact_scan_status: completed
unresolved_items: 0
decision_type: bounded_portfolio_recovery_contract_and_release
decision_source: Owner 在私人 Thread 明確確認修復、發布及安全證據全過後恢復原 Portfolio Paper 的 BA／SA 方案
investment_decision: false
risk_approval: false
execution_authorization: false
paper_expansion_permitted: false
conditional_original_paper_resume_approved: true
live_effect: none
---

# 原 Portfolio Paper 的有界恢復

Owner 批准修復 Portfolio 安全暫停仍保留活動 Context、舊 recovery-status 卻要求
Context 已移除的查核不相容。沿用已實作且已部署的 observation nonce Context、
Simulation snapshot／委託檢查與 canonical Portfolio reconcile；只更新 Host control
及固定 SSM／GitHub 入口，不重建交易映像、不改 Signal、策略、成本、Risk／Broker
交易行為、硬上限或 Context 有效期。受影響鏈為恢復查核 → 真實券商快照 →
SQLite 對帳證據 → 原三條 Portfolio timers → 實際 service result／exit code。

選定方案保留原交易 Context，以同 nonce 的獨立只讀配置及輸出查核券商。
`inspect` 不恢復排程；`verify` 完成真實零部位、零活動／未知委託查核及既有對帳，
仍維持暫停。`resume` 僅接受短期且精確綁定現行 Release、Context／Program SHA
與 immutable image 的請求，並要求原 Broker Context 沒有被改寫、canonical ledger
無 pending／day／multi-day 曝險、服務閒置、沒有未知 Safety Gate、Live stopped。
任何未知、混用、過期或失敗都不能恢复。舊單策略的恢復門檻維持原行為。

恢復由 Repository Owner 的正式 main Workflow 執行，只啟用原 Portfolio 三 timers；
不手動補送錯過的進場，不启用舊 session／EOD。原始 Tool 回應、stderr、秘密和
帳戶身分不保存；固定失敗碼走既有有界 CloudWatch 旁路。並行與中斷驗證只限本次
路徑，安全動作不等待網路觀察或通知。最終短提交使用可辨識且不可覆蓋的 owned
恢復意圖保護新風險；中斷留下 Gate，後續只可在同一綁定與新的安全證據全過後
回收本模組未被其他安全操作碰觸的意圖，不能清除原有或新建立的安全 Gate。

代價為新增一個固定的查核／恢復控制入口與其安全驗證。完成目標回歸、未修改受測物
的獨立檢視、正式同 Runtime 的零委託 verify 後，才執行條件式 resume，核對完整
timer set、服務實際觸發、Context／Program／exact image、SQLite 與 Live 隔離。
發布或局部測試不代表完整交易週期；正式新進場、成交與退出仍待實際時段觀察。
