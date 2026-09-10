# 降低小變更的發布負擔

Owner 於本次對话同意先處理流程與架構，暫停新策略切換，採三批漸進改造。

第一批：分開建置與部署，讓 Development／Dashboard 能使用各自的精確版本；完整隔離候選測試先於 Paper 替換。第二批：集中 Paper 操作與策略執行設定。第三批：按實際受影響行為收斂驗證與過時規則。本批先實作第一批。

## 已選範圍

- 沿用同一 AWS Host、現有 ECR、GitHub OIDC、固定 SSM 控制面與 SQLite；不增加伺服器或一般流程平台。
- 建置只產生不可變映像；發布必須明確指定既有 digest 與目標。
- Dashboard 有獨立 build target、版本指標與失敗回復，維持 OAuth、唯讀 SQLite、無 Broker／Risk／交易秘密。
- Development 發布與研究工作共用自己的鎖，不取得 Paper 的長時間執行鎖，也不更新 Paper／Broker／Live。
- Paper 發布保留既有交易安全檢查與回復；完整隔離測試使用候選映像，最終啟用仍須確認使用相同候選。
- 一口 TMF 日盤、現有計畫損失上限、唯一 Broker 出口、獨立歸零／對帳與 Live 關閉不變。此決定不授權新策略切換。

## 受影響鏈與驗收

Source → 指定 build target → immutable digest → 指定發布目標 → 該目標的 health／最終退出狀態 → 失敗回復。

使用三個實驗驗證：Dashboard 新版本可見而 Paper 的 image／Context／timers／Broker 不變；Development 使用新版研究工具而 Paper 不變；隔離候選測試失敗時不進入 Paper 替換。部署前後以同一正式控制面讀取實際狀態，不以 workflow 綠燈代替。

最小影響檢查只包含 Docker targets、正式 workflows、Host 控制、SSM／IAM 的指定入口、Dashboard 唯讀資料相容性及直接測試。不修改策略、Risk／Broker 交易邏輯、帳戶權限、入金或 Live。

候選 QA 使用私有檔案 namespace 與 SQLite 控制演練，不複製正式 Release 狀態機。獨立 QA 只產生候選 Decision，正式准入必須另取得同 Context 的 canonical Paper 短演練。候選可唯讀掛載該版本的 definition／state／admission 三個凍結資料檔；它們不覆蓋程式或規則，也不因測試通過而安裝到 Paper。策略實際切換仍暫停。

SSM Association 的參數有 65,536-byte 實際上限。Host Source 改為版本化程式包與短 bootstrap，沿用既有 artifact bucket／IAM／change set；以 deterministic package SHA 綁定 Root installer，所有輸入先校驗與暫存後再替換，不以壓縮 inline 字串延續原耦合。

Owner 接續優先批准 Dashboard 快速 CI、固定資料預覽與單一發布入口，策略切換及後續交易架構先暫停。沿用既有合成 fixture 與 Dashboard 發布控制面；push／PR 只檢查，不取得 AWS 或交易能力。正式發布仍明確觸發，build／deploy 內部以同一 digest 接續，Paper 不變。相同 check 命令需遇錯即停並回報實測時間。
