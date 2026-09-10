# 降低小變更的發布負擔

Owner 於本次對话同意先處理流程與架構，暫停新策略切換，採三批漸進改造。

第一批：分開建置與部署，讓 Development／Dashboard 能使用各自的精確版本；完整隔離候選測試先於 Paper 替換。第二批：集中 Paper 操作與策略執行設定。第三批：按實際受影響行為收斂驗證與過時規則。第一批已完成；目前執行下方已批准的第二批離線里程碑。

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

Owner 優先批准的 Dashboard 快速 CI、固定資料預覽與單一發布入口已完成。沿用既有合成 fixture 與 Dashboard 發布控制面；push／PR 只檢查，不取得 AWS 或交易能力。正式發布仍明確觸發，build／deploy 內部以同一 digest 接續，Paper 不變。相同 check 命令需遇錯即停並回報實測時間。


Owner 接續批准第二批：單一 Paper 策略切換入口，先完成隔離里程碑，這批不切正式策略。受影響鏈為已接受候選 → 五檔凍結設定 → 同 image 安裝 → canonical 短演練／原准入 → Context／timers → 實際配置或原狀回復。入口只輸入 strategy@version 與日期；已有相同 executable 的完整候選才進行切換，缺少資料／能力／候選立即回報，不先暫停 Paper。

沿用目前一口 TMF 日盤 provisional 單日測試，成本、退出與硬上限由既有凍結契約承接；既有固定策略仍可恢復。不是無界策略選擇或擴張資格。五檔 configuration closure 只包含 definition、state、admission、signal config、data contract，Paper 與 decision container 共用 readonly mounts。配置身份與 image 分開；Host controller 由既有獨立程式包管理，不再從 Paper image 安裝。舊三個 Trial 手工控制入口在同批移除。

驗收：隔離 Adapter 以同 image A→B；必要步驟失敗及部分 timer 啟用後恢復 A；相同請求不重複安裝；中断保留有界恢復資料；未知委託／部位不得自動復開；configured、runtime_started、full_cycle_completed 分別回報。持久紀錄仍寫 canonical append-only SQLite，不增加資料庫、通用流程引擎或另一套 QA。此離線里程碑不代表正式 Host 已更新、B 已啟動或完整交易日已完成。
