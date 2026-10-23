# 受影響端到端範圍與完成判定

用於 Paper／Live Runtime、部署與營運修復。一般問答、研究與純文件工作不強制輸出不適用的營運欄位。名詞定義見 `CONTEXT.md` 的「端到端營運完成」。

## 完整價值鏈

Market／Data／Research → Strategy／Backtest／Qualification → Policy／Context／Decision／Definition／Registry → Build／Release／Deployment → Scheduler／Trigger → service 最終 Result 與 exit code → Agent／Decision → Portfolio／Risk → Risk／Broker／Order／Fill／Position → 取消／停損／歸零／Reconciliation／EOD → SQLite／Operation Log／Alert／Dashboard → Rollback／Recovery／後續排程 → Paper／Live 隔離

開工先畫出本次實際受影響的那一段與預期終態，不只看正在修改的 Module。

## 範圍

只驗證受影響鏈、直接依賴、失敗回復與使用者可觀察結果；不因「端到端」無界擴張到無關策略、商品、Session、歷史 Evidence 或整個 Repository。

## 完成只對照原目標

- 完成判定回到原定目標與指定對象，執行後不得改寫驗收標準。
- 程式編譯、單元測試、Image 發布、Workflow 綠燈、Agent 產出決策、SQLite 寫入或舊服務恢復，都只能證明該層。
- 指定對象尚未達成原定完成條件、必要下游未執行、失敗或狀態矛盾時，不得宣稱主目標完成。
- 唯讀任務不要求變更對象。原目標若只是安全回滾，驗證恢復即可完成，不強迫重新部署。

## Paper／Live Runtime 逐項判定

1. 正式 Scheduler／Trigger 是否實際觸發。
2. systemd／container／job 的 service 最終 Result 與 exit code 是否符合預期。
3. Agent／Decision 是否有效且被接受。
4. Risk／Broker／Order／Fill／Position 是否正確。
5. 取消／停損／歸零／Reconciliation／EOD 是否完成。
6. SQLite／Operation Log／Alert／Dashboard 是否一致。
7. Rollback／Recovery／後續排程是否回到預期狀態。
8. Live 隔離是否仍成立。

## not_observed 與 UNKNOWN

- cash、Risk 拒絕或尚未到未來交易時間可以是正確結果。沒有實際走過的委託、成交、持倉、停損、歸零或對帳層標記 `not_observed`，不得宣稱完整交易週期已驗證。cash 日算日常流程完成，但委託與成交流程標為未驗證。
- `UNKNOWN`、`failed`、service 非零退出或 Evidence 互相矛盾，必須明確回報實際影響，不得以其他層成功抵銷。

## 完成回報欄位

Paper／Live 與營運修復的回報分開寫明下列四欄，並標明哪些是本次操作、哪些是觀察到的既有狀態。有 Evidence 證明達成才是 `true`；其他情況只能是 `false` 或 `UNKNOWN`：已確認未達成寫 `false`，證據不足或互相矛盾寫 `UNKNOWN`。

- `code_fixed`
- `control_plane_verified`
- `runtime_started`
- `full_cycle_completed`

- Go 編排器（`internal/papercontrol` 的 `deploymentMigrationResult()` 等切版結果）把部署當下尚未觀察到的 `runtime_started`、`full_cycle_completed` 寫成 `not_observed`。引用時照原值，意思與「未證實」相同，不得改寫成 `true`。
- 上一節未實際走過的委託、成交、持倉、停損、歸零或對帳層，另外逐層標 `not_observed`；它描述哪一層沒走過，不取代這四欄。

不得把歷史成功、cash 或局部測試冒充目前正常運作。

## Paper 執行鏈順序

執行由 Go Runtime 負責；修改或驗證時核對以下不變式。實際時點以活動 Release 的 Day Plan 為準。

- 日盤：完整日盤證據可用後，依序結算、保護停損監控、日終歸零、Snapshot、Risk Monitor、Execution Reconcile。停損監控必須在日終歸零之前，順序不可顛倒；收盤後部位必須為零。任何順序錯誤、非零收盤部位或事件鏈不一致都停止。
- 夜盤與跨午夜（只在 Release 實際有此 Exposure 時；流程與測試必須由活動 Release 固定，不得沿用退役策略的腳本或退役 Contract 的測試，見 [operational-release.md](operational-release.md)「Exposure Scope」）：行情必須落在 Context 授權的時段，凌晨行情的交易日映射回夜盤開始日。依序停止新風險、以正式 Tool 暫停一般監控並交由分層歸零接管、檢查委託與部位、先停損監控再收盤歸零、由獨立安全程序重新驗證並必要時降低曝險，最後由另一個獨立程序以 Snapshot 與 Reconcile 證明零 submitted 委託及零部位。
- 日盤與夜盤共用帳戶時，非目前 Context 的部位必須為零，並以 `paper-aggregate-snapshots` 產生 Risk 唯一接受的跨 Context 帳務快照；非目前 Context 仍有部位時命令必須拒絕。
- 開倉委託的價格類型依活動 Context。限價是可接受的成交邊界，未觸及即不成交，不得改用市價追求成交。
- 正式環境 Kill Switch 啟用、狀態遺失或無法驗證時停止；Paper／Simulation 不得切換到正式環境。

## 交易安全終態先於治理

委託、部位、取消、停損、歸零及 Reconcile 確認後立即封存不可變的交易安全終態。交易安全主線與非同步治理的分界、`unknown`／`failed_closed` 語意與 AI Cost 只通知，以 `.claude/rules/paper-runtime.md` 為準。

## 異常告警

- 正常執行不外送通知。
- 異常由 Host 控制面（`internal/papercontrol` 的 `Alert`）寫成去識別的本機告警檔（`/var/lib/aiql-host/alerts/`，Owner 以 `aiql-agent-paper acknowledge-alerts` 確認）與 journald `aiql-alert` err 行；去識別的 Alert 紀錄留在 Runtime SQLite（notification 回執 `local_recorded`、`ops schedule watchdog` 寫入的 `alerts`）與 Operation Log，不建立逐封 Repository 檔案。
- 正式投遞不依賴本機 Credential Store、Agent 或 Connector；外部通知與送達回執不是 Runtime 證據，不得覆寫 SQLite 紀錄。
- 異常本身依「停止條件」停止當次新增風險。告警紀錄失敗或 `UNKNOWN` 不額外阻止 Paper，也不解除既有的停止；仍保留 SQLite Alert，不得重送交易，也不得聲稱 Owner 已看到告警。
- 通知 Connector 的重寄與更正規則以 `.claude/rules/tools-cli.md`「通知」為準：已接受或結果不明時不得盲目重寄。

## 停止條件

資料、Regime、Signal、Snapshot、Risk、Authorization、Broker Event 或對帳證據任一無法驗證時，當步停止；不得繞過或補造。通知送達 `UNKNOWN` 本身不阻止 Experimental Paper（`rules/experimental-paper-entry.md`），但仍不得聲稱已送達。
