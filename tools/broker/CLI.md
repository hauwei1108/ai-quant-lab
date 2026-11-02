# Broker CLI

Broker CLI 是唯一券商出口。模式由任務 Context 明確指定，不從環境變數取得。

目前提供永豐 Shioaji 台灣期貨正式環境唯讀能力，以及用途受限的模擬測試能力：

```text
broker health [--context <task_context>]
broker capabilities --context <task_context>
broker accounts --context <task_context>
broker balance --context <task_context>
broker positions --context <task_context>
broker snapshot --context <task_context> --output <workspace/risk/snapshots/*.json> [--dry-run]
broker orders --context <task_context>
broker reconcile --context <task_context> --snapshot <workspace/risk/snapshots/*.json> --output <workspace/broker/reconciliations/*.json> [--dry-run]
broker kill-switch --context <task_context> --action status
broker kill-switch --context <task_context> --action activate --reason <reason> [--dry-run]
broker execution-submit --context <task_context> --authorization <authorization.json> --client-order-id <id> [--dry-run] [--confirm-simulation]
broker execution-status --context <task_context> --client-order-id <id> [--refresh]
broker execution-cancel --context <task_context> --client-order-id <id> [--dry-run] [--confirm-simulation]
broker execution-reconcile --context <task_context> --client-order-id <id> [--refresh]
broker execution-evidence --context <simulation_context> --cycle-id <agent-paper-YYYYMMDD>
broker paper-settle --context <task_context> --client-order-id <id> --market-evidence <market-summary.json> [--dry-run]
broker paper-monitor-stops --context <task_context> --market-evidence <market-summary.json> [--dry-run]
broker paper-risk-exit --context <task_context> --market-evidence <fresh-market-quote.json> --decision <rejected-risk-monitor.json> [--dry-run]
broker paper-close-eod --context <task_context> --market-evidence <market-summary.json> [--dry-run]
broker paper-close-session --context <task_context> --market-evidence <fresh-market-quote-or-complete-summary.json> [--dry-run]
broker paper-snapshot --context <task_context> --market-evidence <market-summary.json> --output <workspace/risk/snapshots/*.json> [--dry-run]
broker paper-aggregate-snapshots --context <task_context> --snapshot <day.json> --snapshot <night.json> --output <workspace/risk/snapshots/*.json> [--dry-run]
broker simulation-capabilities --context <task_context>
broker simulation-snapshot --context <task_context> --output <workspace/risk/snapshots/*.json> [--dry-run] [--check-orders]
broker simulation-profit-loss --context <simulation_context> --trading-date <YYYY-MM-DD>
broker simulation-instrument --context <task_context> --contract TXFR1|TMFR1
broker simulation-recovery-order --context <task_context> --client-order-id <agent-paper-replay-...-entry|exit> --confirm-simulation
broker simulation-test-futures-order --context <task_context> --contract TXFR1 --quantity 1 --client-order-id <id> [--dry-run] [--confirm-simulation]
```

在 Repository 根目錄以 `.\broker.cmd` 呼叫。

## 命令

### `broker health`

- 不登入券商。
- 只回傳 Shioaji SDK 與 `SHIOAJI_API_KEY`、`SHIOAJI_SECRET_KEY` 的「可用／不可用」。
- 不回傳秘密內容、格式、長度或前綴。

### `broker capabilities`

- 建立短暫唯讀連線，確認期貨帳戶與 SDK 能力。
- 不抓取商品契約、不訂閱委託成交事件、不啟用 CA。
- 明確回傳目前未開放的交易命令。

### `broker accounts`

- 只列出期貨帳戶類型、簽署狀態、預設狀態與不可逆 `account_ref`。
- 不輸出身分證、姓名、使用者名稱、分公司代號或帳號。

### `broker balance`

- 台灣期貨的「餘額」對應 Shioaji `margin()`。
- 期貨帳戶的 `signed` 必須為 `true`，否則在本地直接停止。
- 回傳權益、可用保證金、原始保證金、維持保證金、追繳與風險指標等帳務欄位。
- 不使用只適用證券帳戶的 `account_balance()`。

### `broker positions`

- 使用 Shioaji `list_positions(account=futopt_account)`。
- 期貨帳戶的 `signed` 必須為 `true`，否則在本地直接停止。
- 回傳商品、方向、口數、均價、現價與未實現損益。
- 不回傳帳號及券商原始物件。

### `broker snapshot`

- 只接受 `mode: production_read_only` 的任務 Context。
- 單次正式唯讀連線依序呼叫期貨 `margin()` 與 `list_positions()`。
- 直接產生 Risk Tool 可讀取的已驗證 JSON Snapshot，時間欄位固定為字串。
- Snapshot 包含權益、可用保證金、目前總口數、當日已實現／未實現損益與停止條件。
- 輸出只能位於 `workspace/risk/snapshots/`，必須使用 `.json`，且永不覆寫既有檔案。
- `--dry-run` 不登入、不建立檔案。
- 不輸出帳號、姓名、身分證、API Key 或 Secret。

### `broker orders`

- 只接受 `mode: production_read_only` 的任務 Context。
- 呼叫 Shioaji `update_status()` 與 `list_trades()` 讀取 SDK 當前可見的期貨委託／成交狀態。
- 回傳商品、買賣、價格、數量、委託條件、狀態與成交數量。
- 不建立、修改或取消委託，不啟用 CA。
- 不回傳帳號、委託 ID、狀態 ID、`custom_field` 或券商原始物件。

### `broker reconcile`

- 只接受 `mode: production_read_only` 的任務 Context。
- 輸入必須是 `workspace/risk/snapshots/` 中由 Broker Tool 產生且標記為已驗證的 Snapshot。
- 重新查詢權益、可用保證金、部位與委託狀態；Snapshot 必須在 60 分鐘內，金額容許差為 1 元，口數與部位筆數必須完全一致。
- 對帳結果只能寫入 `workspace/broker/reconciliations/`，必須使用 `.json`，且永不覆寫既有檔案。
- 不一致仍會寫入完整稽核產物，並以 Exit Code 7 阻斷後續流程。
- `--dry-run` 只驗證路徑與 Snapshot，不登入、不建立檔案。

### `broker kill-switch`

- 這是本地狀態紀錄，不呼叫券商 API，也沒有其他讀者：Paper Runtime、Host Broker gateway 與 Go 控制面都不讀 `workspace/broker/kill-switch.json`。Paper 的實際緊急停止是 Owner 在主機執行的 `sudo aiql-agent-paper deactivate`（停用交易 timers）或 `sudo aiql-agent-paper safe-close`（取消、歸零、對帳後停用），兩者都留下 Recovery Gate。
- `--action status` 查詢狀態；狀態檔不存在時依 fail-closed 原則視為已啟用。
- `--action activate` 必須提供 8 至 200 字元理由，並寫入 `workspace/broker/kill-switch.json`。
- 重複啟用是冪等操作，不會重寫或變更第一次啟用紀錄。
- CLI 不提供停用命令；日後任何正式交易命令都必須先驗證此狀態。

### 授權 Execution 生命週期

- `execution-submit` 只接受 Risk Tool 發行、尚未過期且 task/mode 完全相符的 Execution Authorization。
- Broker 直接使用 Authorization 內的精確 order；CLI 不接受方向、口數、價格等覆寫參數。
- 支援 `paper` 與 `simulation`；不接受 `live`，也不會連線正式環境。
- Paper submit/cancel 只建立本地稽核事件，不送券商委託。
- Simulation 必須指定 `--confirm-simulation`，SDK 硬性使用 `simulation=True`。
- 永豐模擬測試 Adapter 固定使用官方要求的 `FuturesOCType.Auto`；Risk 核准的 `position_effect` 仍保留於 Authorization 與稽核，不能由 Agent 修改。
- `execution-status` 預設只驗證本地事件鏈；Simulation 指定 `--refresh` 時會登入模擬環境，以 `custom_field` 唯一對應委託並追加外部狀態事件。
- `execution-cancel` 只允許取消同一 `client_order_id`；Simulation 必須以不可逆 `custom_field` 安全找到唯一委託，找不到即停止。
- Simulation `execution-cancel` 呼叫券商後必須再次確認外部狀態已是 cancelled、filled 或 rejected；仍為 Submitted／PreSubmitted 時記錄未確認事件並失敗關閉，不得回報已取消或允許補救單。
- 一口 Simulation 委託若一般取消後仍為活動狀態，Tool 可依官方減量介面把唯一剩餘口數減掉一次，再刷新整個期貨帳戶；最後仍非終態就失敗關閉。此 fallback 只能減少既有委託，不得建立新單或改價。
- `execution-reconcile` 核對 Authorization 雜湊、精確 order、task 與事件鏈；Simulation 只有指定 `--refresh` 且外部狀態與最後事件一致時，才回傳 `external_state_verified: true`。
- `execution-evidence` 不登入券商，驗證精確 Cycle 的 entry／exit／recovery-exit 原始授權與事件鏈，回傳去識別的委託、事件摘要及原始雜湊。一般 Context 仍要求相同 task；唯一且限定 Cycle 的 `risk_reducing_only` Context 可讀取已驗證原 owner，供取消、歸零與對帳使用，不能建立開倉委託。封存成功不等於券商現況已驗證。
- Simulation 成交價格只取自 SDK `status.deals`，數量必須與已成交量吻合；缺失或矛盾時保留未知，不以委託價、停損價或進倉均價補成平倉價。事件鏈與 SQLite 封存保留有效價格與數量。
- `simulation-profit-loss` 只登入 Simulation，經官方 `list_profit_loss` 讀最近31天內的一個交易日，僅回傳 TMF 去識別價格、數量、費稅與損益，不推定策略歸屬、不送單或寫入交易狀態。淨損益僅在價格、方向、數量、費稅與券商損益相符時呈現；缺資料不補零。Runtime 的 `paper-day trade-report` 以獨立暫存 Context 查詢後追加到 SQLite。
- 補查也會讀取 `list_trades().status.deals`，只接受當日Cycle的唯一標記、TMF、一口、正確開平倉種類及同日成交時間。完整唯一的進出場可計算毛損益；費稅與淨損益須再與同日同契約同價格的唯一帳務紀錄相符。帳務日期接受ISO與YYYYMMDD；其他日期只計入診斷，不套到今天。重複、缺失、不同日期或不一致資料保留未知，不以委託價補成交價。
- Go Runtime 將此摘要寫入 append-only SQLite；獨立安全程序只清理自己建立的 Context。Host 只有在安全對帳、永久封存成功且主程序已停止後，才移除當日 execution 暫存與共用 Context。
- 每個 Request 與 Event 都使用 SHA-256 串接，事件只能新增、不得覆寫。
- 相同 `client_order_id` 重送只回放狀態；若綁定不同 Authorization 則拒絕。

### Paper Broker 成交與帳務

- 只接受 `mode: paper`，不登入 Shioaji，固定 `production_accessed: false`。
- 規則來自版本化 `rules/paper-broker-policy.yaml`；策略升級至 Paper 前必須由人類確認 Context 的初始權益與風險限額。
- `paper-settle` 只接受與委託商品一致、由 Market CLI 保存的完整 TX／TMF 日盤 `summary` JSON，並把行情 SHA-256 寫入不可變 Execution Event Chain。
- 盤中循環時，`paper-settle`也接受同一明確契約、`fresh=true`且在Context秒數上限內的`market quote`。限價尚未觸及時維持`submitted`且不新增Event；觸及後才以委託限價建立本地Paper Fill。即時Quote不允許推定MKT開盤成交。
- `paper-monitor-stops`會先從不可變Event Chain確認是否有開放Paper部位。零開放部位時直接回傳已驗證零曝險，不讀取或驗證報價；因此過期Quote不得單獨構成零曝險的重大異常。有開放部位時仍強制要求同契約、時效合格的Market Evidence。
- ROD 限價單只有買單日低價觸及限價、或賣單日高價觸及限價時成交；成交價固定為委託限價，不給予有利開盤改善。未觸及則在該完整日盤後 `expired`。
- 市價單以日盤開盤價加上固定不利滑價；IOC／FOK 與部分成交因缺少盤中逐筆證據而 fail-closed。
- `paper-monitor-stops` 只執行 Risk Authorization 已綁定於開倉的 `protective_stop_price`；多單以日低、空單以日高判斷觸及，跳空採開盤與停損價中較不利者。日線同時觸及進場與停損時保守視為先進場再停損。
- `paper-monitor-stops`與`paper-snapshot`也接受新鮮、唯讀、明確契約一致的`market quote`，用當下last執行停損觸發與未實現損益標價；stale、未綁時區、非唯讀或契約不符一律拒絕。
- `paper-risk-exit`只接受同一Task、尚未過期、不可覆寫且結論為`rejected`的Risk Monitor Decision；Decision必須綁定Context、Broker Snapshot及Risk Policy雜湊。它只以同一新鮮Quote把現有Paper部位降為零，不可新增、反轉或登入正式Broker。
- 保護性停損會追加不可變 Event，不可由 Agent 移遠或取消；沒有停損欄位的 Policy 1.1 開倉會 fail-closed。
- `paper-close-eod` 只接受 Context 明定 `strategy.end_of_day_flat_required: true` 的 Paper 任務；它用同一份完整日盤 Market Summary 的明確契約 `close` 價格，將仍開放的日內部位強制歸零並計入平倉費用。
- 收盤歸零是已授權開倉的不可取消保護性退出，不是 Agent 的新投資判斷。若該日已觸及保護停損但尚未執行 `paper-monitor-stops`，命令會 fail-closed；已停損或已歸零者冪等略過。
- `paper-snapshot` 從同一 task 的不可變 Fill Event 重建部位、已實現／未實現損益、費用、保留保證金、權益與可用保證金。
- TX 與 TMF 使用各自不可變 Paper Policy；TMF 每點10元，暫用每單邊40元保守費用假設，Paper 啟動前仍須以永豐實際費率校正。
- Paper Snapshot 保存同 task、同商品的帳戶高水位與峰谷回撤，供 Risk Policy 1.1 強制監控。
- Snapshot 可直接交給 `risk monitor`；但它是 Paper 模擬證據，不是券商或 Live 成交證據。
- 相同已結算委託重送只回放終態，不會重複成交或重複入帳。
- Context若明定單一`night` Session，Broker只接受15:00至次日05:00的新鮮即時Quote或已完成夜盤Summary；凌晨Quote的交易日會映射回前一日，日盤Context不得使用夜盤Quote。
- `paper-close-session`是夜盤降低曝險與強制歸零命令；現行TMF Paper於04:50主要執行，
  04:55獨立安全檢查仍有曝險時可再次冪等使用。命令可使用新鮮明確契約Quote，不必等待
  05:00後才可能取得的完整日線；05:00必須以完整Summary、Snapshot與Reconcile驗證零submitted
  及零部位。成本、Memory、Repository Audit、Research、通知或Live Review失敗不得阻止本命令。
- `paper-aggregate-snapshots`只接受Context明定的完整`aggregate_task_ids`，合併日盤與夜盤Paper權益、當日損益、保證金、口數及高水位。非目前Context若仍有部位即拒絕，避免兩條Automation各自忽略同一20萬元帳戶的風險。

### `broker simulation-capabilities`

- 只接受 `mode: simulation` 的任務 Context。
- SDK 建構硬性指定 `simulation=True`，無正式環境切換參數。
- 驗證模擬登入、期貨帳戶與 SDK 版本，不送出委託。
- 不啟用 CA、不訂閱交易事件，完成後立即登出。

### `broker simulation-snapshot`

- 持倉的 TMF 券商代碼以該精確契約的 metadata 轉為 `TMFYYYYMM`，供既有 Runtime 對帳；Shioaji 1.7 使用 `contracts.get(code)`／`info(contract)`，legacy 使用完整契約資料。代碼、商品、有效月份與可用 symbol 必須一致；未知、近月別名或衝突拒絕，不以目前年份或近月替代。方向、口數、價格及損益保持券商原值。
- 失敗時 `error.details` 保留白名單 `failure_stage`、`exception_type`、`failure_kind`、`elapsed_ms` 與可由固定 SDK 例外契約判定的 `provider_code`。支援固定 Shioaji 1.7.7 的例外與內建類型；未知類型仍為 `OtherError`／`unknown`。不輸出原始訊息、traceback、帳號或憑證。已知讀取逾時／連線失敗統一使用既有 `broker_timeout`／`broker_unreachable`，不再依第三方訊息文字分類；既有權限拒絕與 exit code 保持有效。
- CLI 與 Host worker 每個請求只讀一次。Go Runtime 的共用快照讀取流程最多追加一次三秒內的唯讀重試，首次讀取最多三十秒，並受原 caller deadline／取消約束。只有明確的傳輸或 SDK 讀取 timeout／connection 可重試；Context、權限、維護、未知 SDK、錯誤格式、過期或帳務不一致均停止。從不重送委託，也不以舊快照代替新事實。
- 第一次失敗及第二次讀取的結果以 `broker.snapshot_read`、`read_attempt=1|2` 追加到既有 SQLite Operation Log，最終命令失敗保留同組診斷，Host 的去敏診斷進 journal。舊紀錄不回填；診斷不清除 Recovery Gate 或恢復排程。
- 正式 Gateway 的 `simulation-snapshot` 使用同 exact-image 的受限子程序重用 Simulation 連線。每次重新驗證 active Context、刷新所要求的委託及讀取部位，寫入前確認 Context bytes 未變；不快取快照、授權或委託事實。連線最多十五分鐘，台北跨日或 SDK 失敗後重新建立；閒置兩分鐘結束。秘密輪替更換子程序；其他 Broker 命令維持原出口，不進入這個只讀 worker。
- Gateway 使用私有繼承 socket 傳遞結果，SDK 原生輸出與回應通道隔離；Runtime 取消會關閉原 socket，Host 終止未完成的 worker，清理該次新建的快照暫存物，讓後續安全操作繼續。既有 Snapshot 不得覆寫或刪除。

- 恢復查核可指定 `--check-orders`，依[官方狀態查詢契約](https://sinotrade.github.io/tutor/order/UpdateStatus/)先刷新模擬期貨委託，再取得部位。只回傳去識別的委託數、活動數與未知狀態數；未知不可視為零掛單。此選項不建立、取消或修改委託；一般 Snapshot 的欄位契約保持原樣。

- 只接受 `mode: simulation`，SDK 硬性使用 `simulation=True`。
- 查詢模擬期貨 margin 與 positions，產生 Risk Tool 可直接驗證的 Snapshot。
- 輸出只能位於 `workspace/risk/snapshots/`，不可覆寫。
- 明確記錄 `simulation: true`、`production_accessed: false` 與 `test_fixture: false`。
- `--dry-run` 不登入、不建立檔案。

### `broker simulation-instrument`

- 只允許查詢已驗證白名單的 TXFR1 與 TMFR1。
- 回傳合約代碼、交割月份、參考價、漲跌停、契約單位等白名單欄位。
- 只提供資料，不替 Agent 選擇委託價格。
- 使用 `simulation=True`，不啟用 CA、不訂閱行情。

### `broker simulation-recovery-order`

- 只接受一筆精確綁定的 `agent-paper-replay-*` Simulation 委託與 `--confirm-simulation`。
- 以不可逆 `custom_field` 唯一找到該委託；仍掛單時只取消該單，已成交時不反向送單並回報 `filled`。
- 找不到、對應不唯一或取消後仍是活動狀態時 fail closed。
- 輸出不含帳號、券商委託 ID 或 `custom_field`，不得用於日常進場或 Live。

### `broker simulation-night-probe`

- 只回答一個問題：永豐模擬環境在 20:00 後的夜盤收不收期貨委託（issue #245）。官方文件的 08:00–20:00 是「測試報告服務」時間，沒說模擬環境夜間不收單。
- 送一張 TMFR1 一口買單，價格設在跌停價，委託條件 IOC：正常市場不會成交，也不會留下掛單，不建立部位。
- 只在平日夜盤 20:00–04:30（台北）執行，避開夜盤開盤與 04:50 歸零。只接受主機動作自己寫的 `agent-paper-night-probe-<24 hex>.json` 測試 Context（`task_id: agent-paper-night-probe`），委託編號必須是當下這一分鐘的 `night-probe-YYYYMMDDHHMM`。
- 送單前先確認模擬帳戶沒有部位、沒有未完成委託，且最新價離跌停至少 2%；任一不符就拒絕，不送單也不留稽核。
- 送出後查一次狀態；若仍是委託中就送取消並再確認。結果不是取消、退回或成交時回報狀態不明（exit 7），稽核記為未解決，之後的探測一律拒絕，直到人工確認。
- 同一編號已有稽核紀錄就拒絕，絕不重送；結果只回報是否被模擬環境接受、是否成交與最終狀態。
- 本機 guard 拒絕直接呼叫；只由主機動作 `night-probe` 經 Broker gateway 執行，主機動作同時持有 Paper 的 runtime 與安全鎖；Recovery Gate 存在時拒絕。

### `broker simulation-test-futures-order`

- 專門用於永豐期貨 API 簽署測試，不是一般策略交易命令。
- 只接受 `mode: simulation`、`TXFR1`、一口、買進、參考價限價、ROD、Auto。
- 必須提供唯一 `client_order_id`；相同 ID 的完成紀錄只回放結果，不重送委託。
- `--dry-run` 不登入、不送單；實際測試必須指定 `--confirm-simulation`。
- 只在台北時間週一至週五 08:00–20:00 執行；18:00 後另需 `--confirm-taiwan-ip`。
- 寫入 `workspace/broker/simulation-tests/<client_order_id>.json` 稽核紀錄。
- 稽核檔與 stdout 不包含 API Key、Secret、姓名或券商帳號。
- 此命令永遠使用 `simulation=True`，不得共用正式環境交易出口。

## 尚未實作

以下正式環境命令只保留在未來契約，不存在於目前 CLI：

```text
broker buy
broker sell
broker cancel
```

因此目前 Broker Tool 無法建立、修改或取消任何正式環境委託。Paper 與 Simulation 只能走 Risk Authorization 與 Event Chain；舊的固定模擬測試命令仍只用於 API 簽署測試。

## 安全與副作用

- 只從程序環境讀取 `SHIOAJI_API_KEY` 與 `SHIOAJI_SECRET_KEY`。
- 不建立、不讀取 `.env`。
- 正式唯讀命令使用 `simulation=False` 查詢真實期貨帳務，但不啟用 CA，且沒有正式交易命令。
- 模擬測試命令硬性使用 `simulation=True`，只允許固定的一口 TXFR1 測試委託。
- 登入設定 `fetch_contract=False`、`subscribe_trade=False`。
- 每次命令完成後立即登出。
- 一般唯讀查詢不寫入 Workspace；跨 Agent 紀錄由 Workflow 另外建立。
- `broker snapshot`、`broker reconcile` 與 `paper-snapshot` 的輸出都限制在指定不可覆寫目錄。
- `broker kill-switch --action activate` 只建立本地安全狀態，不修改券商狀態，也不會停止正在執行的 Paper；要停 Paper 由 Owner 在主機執行 `sudo aiql-agent-paper deactivate`／`sudo aiql-agent-paper safe-close`。
- Kill Switch 保護未來正式環境交易；Paper 與明確授權的 Simulation 使用隔離環境，不會因此被誤認為實盤。

## JSON 與 Exit Code

輸出遵循 `tools/common/CLI_PROTOCOL.md`。

| Code | 意義 |
|---|---|
| 0 | 成功 |
| 2 | 輸入或 Context 無效 |
| 3 | SDK 或必要秘密不可用 |
| 4 | 期貨帳戶或資料不可用 |
| 6 | 永豐服務、登入或查詢失敗 |
| 5 | Execution Authorization 無效、過期或任務不符 |
| 7 | 稽核／事件鏈無法驗證、對帳不一致或輸出已存在 |
