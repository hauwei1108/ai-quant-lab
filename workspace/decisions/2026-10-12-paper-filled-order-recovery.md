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
