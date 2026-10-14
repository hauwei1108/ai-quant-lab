# Broker 快照查詢與有界恢復重構

Owner 在 2026-10-14 查詢 Paper 反覆停止的原因後，明確要求「幫我重構」，
確認前述券商連線、錯誤分類及唯讀有界恢復方向。本決定授權 Development
與 Milestone Verification；正式交易環境發布、事件後恢復與 Live 仍依既有權限。

目標是讓正式 Portfolio 查詢遇到已辨識的短暫讀取失敗時，有一次可追查的
有界恢復；持續失敗或未知帳務仍安全停止。歷史 `OtherError` 已丟失的例外
不能回填，本次不宣称已找回 10/13 SDK 原始根因。

沿用現有 Gateway、固定 Shioaji 1.7.3、Python Snapshot producer、Go reader、
Portfolio caller、append-only SQLite、Risk 與原先單一策略的三秒傳輸重讀。
改為共用讀取恢復，不另建委託、風控或帳本系統；既有 TMF 持倉代碼正規化
與成對安全恢復維持有效。

Gateway 為 `simulation-snapshot` 管理一個 Simulation-only 子程序，只有固定
快照命令可進入。SDK 連線最多十五分鐘、跨台北日期或錯誤後更換，閒置兩分鐘
退出；每個請求仍驗證 Context、重新讀取委託／部位並確認 Context 未在讀取
中改變。結果只經私有繼承 socket，不混入 SDK stdout／stderr。子程序使用
原 Broker Secret 注入邊界，不取得 AWS、OpenAI 或 Live 能力。

固定例外名稱／繼承關係映射為安全的錯誤種類與已知狀態碼，保留耗時，不解析
第三方訊息來決定重試。首次快照最多三十秒，符合分類才追加一次最多三秒的
讀取；Context 取消會關閉 Gateway socket 並終止工作程序。權限、維護、未知
錯誤、無效或矛盾 Evidence 都不重試；不新增、重送、取消或修改委託。

受影響鏈：SDK 登入／查詢 → Snapshot 契約 → Host Gateway → Go HostTool
取消 → 共用快照恢復 → Portfolio 輪詢／成交確認／對帳 → 既有安全終態；
診斷另追加至 Operation Log／CloudWatch。原 Safety Gate、獨立安全服務、
策略版本、商品／Session、硬上限與 Live 關閉均保持。沒有新增排程或自動
清除 Gate；重試用完仍走原安全收尾與暫停。

驗證必須涵蓋真實 Python producer 到 Go Portfolio 的失敗／恢復，以及 Linux
實際子程序的 Context 撤銷、錯誤、逾時、取消、秘密輪替、晚到快照清理與
禁止交易命令；相關 CI 與 Image build 必須執行這些測試。由未修改受測物的
獨立檢視核對取消、對帳、冪等與秘密邊界。

部署需要同一候選的 Runtime／Host Broker exact image，以及診斷投影的 Host
bundle；沿用現有發布、零委託演練、最新零部位／零掛單與對帳、失敗回滾入口。
未通過正式環境驗證或未實際發生的交易週期，只能回報尚未觀察；離線與 CI
通過不能表示 Paper 已恢復或整日完成。
