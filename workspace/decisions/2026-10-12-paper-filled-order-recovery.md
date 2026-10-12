# 已成交 Portfolio 委託的有界修復

Owner 在 2026-10-12 得知模擬委託已成交、Portfolio 帳本仍 pending，且安全平倉與
對帳失敗後，明確要求「趕快修復」。本次目標是恢復既有成交確認、持倉入帳與
安全退出，驗證無殘留掛單／部位及 canonical 對帳，再按既有權限恢復原 Paper。
沿用既有策略 Program、版本、商品、Session、口數與損失上限；不補送新進場，
不改 Signal、Risk 拒絕、Broker 唯一出口或 Live 關閉邊界。

第一個必要查證是現行正式 Broker Snapshot 與 Go reader 的持倉欄位是否一致。
既有 recovery-status 只回傳總數，不足以分辨非空部位的代碼或價格格式問題。
在同一已驗證 Snapshot 的記憶體處理中，追加最多兩筆去識別、白名單欄位，
不新增券商呼叫、不保存原始快照、不改变安全判定或 Gate。只更新 Host 包，
保留現行 Runtime exact image 與 Context。這個觀察成功不代表交易故障已修復。

取證先於交易實作：以正式觀察建立可重現回歸後，才修改實際失敗路徑。
既有範圍內安全修復依 experimental-paper-fast-path：目標安全回歸、未修改
受測物的獨立檢視、最終 exact Runtime 無委託演練，及真實既有委託／部位
的安全終態核對。未知或失敗時保持 Paper 暫停與 Recovery Gate，不覆寫
原始成交、委託或帳本紀錄。

正式補證確認 Broker 回傳明確月份的短代碼，Go reader 的既有契約則要求
`TMFYYYYMM`。修復在 Python Snapshot producer 使用同一 Simulation session 的
精確合約 metadata 正規化，保留其他持倉事實；未知或互相矛盾的映射仍拒絕。
跨語言回歸使用實際 producer 與 Go reader，涵蓋正常成交確認及已成交 pending
的安全恢復，不直接注入已正規化的 AccountSnapshot 來繞過故障介面。

Owner 隨後明確選擇 A，批准新增有界的成對修復發布。現行一般切版要求先零部位，
與本次舊 reader 無法讀取非空部位形成互鎖；原一般切版與 Gate 規則維持不變。
新流程只擴充既有 Owner-only `paper-portfolio-recover` 的固定 `repair` mode。
請求綁定原 Release／Context／Program／image、已建置掃描的目標候選及當日原成交單，
最長十分鐘；保留策略、Risk、商品、Session、期限與權限。整段保留 Safety Gate，
全部交易 timers 停用，利用既有底層 Release 准入、無委託演練與 Context 安裝命令
建立相符版本，再走原 Runtime 的成交确认、日盤安全平倉與 canonical 對帳。

修復只讀取 canonical ledger 的精確身份做邊界檢查；帳本更新仍由 Go Runtime
append-only 寫入。中斷保留 AWS Host 上的短期恢復狀態，不在 Repository 保存
營運 Evidence。安全操作前可在原帳本與服務未變時恢復原相符版本；退出開始後
維持新版本以完成同一筆委託，不盲目回滾。成功仍暫停並保留 Gate，不由此新增
進場、解鎖 Live 或自動解除安全事件後的恢復批准。

Owner 隨後明確要求「修到明天 paper 能正常運作」，授權在原批准策略與風險範圍內
恢復日常 Paper。恢復先沿用已完成的目標回歸、獨立檢視與同 exact Runtime 控制演練，
再以全新 Simulation Snapshot 與 canonical Reconciliation 確認零部位、零活動／未知
委託，經既有 `runtime-complete-recovery` 清除本次安全 Gate，再由精確綁定的
`paper-portfolio-recover mode=resume` 恢復完整 Portfolio timer set。不補送錯過的進場，
不延長 Context、不擴大策略、Session、硬上限或 Live 權限；恢復後驗證實際排程
觸發與 service 最終結果。明日交易日的成交及收尾只能於實際觀察後判定完成。
