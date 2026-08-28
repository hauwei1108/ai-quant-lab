# Dashboard Read Model v1

## 範圍

`internal/dashboard` 是 Paper／Live 的唯讀 observability seam。它不建立交易狀態副本、不執行 migration，也不呼叫 Strategy、Risk、Broker、Shioaji 或任何控制命令。每個 `Reader` 建立時固定一個 `mode`（`paper` 或 `live`）與一組 SQLite 路徑；HTTP request 不能切換 mode。日常與歷史 view 都先取得同一個固定 mode 的 Evidence Snapshot，再各自投影，因此不會因為不同讀取路徑而替同一份 Evidence 賦予不同語意。

目前只提供資料層與可掛載的 `net/http` Handler，不新增服務程序、排程、IAM、Secret、Container 或 deployment 行為。

## 來源與可信度

| Dashboard 資料 | 來源 | v1 語意 |
|---|---|---|
| Decision | Operation Log `agent.decision`、Runtime `paper.agent_session.state`／`paper.agent_decision` | 只取已保存的 action、side、strategy identity 與可公開的白話 rationale；不暴露隱藏推理 |
| Gap Check | Operation Log `strategy.opening_gap_guard`、Agent state `agent_entry_reduced_to_cash` | 只呈現事件，不重算 Strategy |
| Risk | Operation Log `risk.*`、TMF audit `stop_checked` | 只呈現已保存的 Risk 結果，不重新執行 Risk |
| Order / Fill / Exit | Operation Log 的 order／broker stage；可靠 TMF audit 的 `filled`、`stop_filled`、`force_flat` | audit chain 通過驗證時可顯示價格、費用與 realized P&L；Operation Log 只有 observed 欄位 |
| Position | 已驗證 TMF audit chain 的最後狀態；Agent Paper 的成功 snapshot／reconcile observation | Agent Paper 欄位可能是 observed，不能補造 entry/current/stop |
| P&L | TMF audit `realized_pnl_delta_twd`、`fee_delta_twd` 與 snapshot mark | cumulative 只由可驗證 audit chain 計算，Agent Paper 缺來源時回傳 `null` |
| EOD / Reconcile | Operation Log、Agent day result、Runtime schedule／cycle evidence | 只整理狀態，不觸發安全動作 |

Runtime SQLite 以 SQLite `mode=ro` 開啟。讀取器不會建立不存在的 DB；底層資料庫 handle 也不在公開 Interface 暴露。Operation Log 若未設定或不可讀，其他資料仍可讀，但 timeline 會標記 gap，system status 為 `warning`。

## HTTP contract

`Handler(reader)` 使用完整的 `DashboardReadModel` interface，僅接受 `GET`。日常與歷史投影都不是可選 capability；任何 adapter 必須完整實作它們。所有 response 都包含：

- `schema_version: 1`
- 固定的 `mode`：`paper` 或 `live`
- `trading_date`：預設為 `Asia/Taipei` 當日，也可用 `?trading_date=YYYY-MM-DD`
- `unknown_fields`：目前資料無法可靠證明的欄位；未知值本身是 JSON `null`

可用 endpoints：

```text
GET /today
GET /position
GET /trades?limit=20
GET /pnl
GET /timeline
GET /system-status
```

## 歷史唯讀延伸

為了讓 Dashboard 不只回答「今天」，同一個固定 mode 的 Reader 另外提供：

```text
GET /history/bounds
GET /history/performance?range=today|7d|1m|3m|ytd|all|custom&from=&to=
GET /history/trades?range=...&from=&to=&strategy_id=&product=&side=&limit=&offset=
GET /history/strategies?range=...&from=&to=&strategy_id=
GET /history/operations?range=...&from=&to=&limit=&offset=
GET /history/day?trading_date=YYYY-MM-DD
```

`all` 以目前 SQLite 中最早／最晚的可觀察日期為範圍；`custom` 必須同時提供
`from` 與 `to`，兩端均包含。`7d` 是今天往回含今天的七個日曆日；`1m`／`3m`
是往回一／三個月且不重複邊界日；`ytd` 從台北時間當年一月一日開始。若指定
期間中有沒有任何 Evidence 的日期，`missing_dates` 會列出，不能把它們當成零。

歷史交易是以一個 cycle 的進場與出場組成 round trip：

- `completeness=complete` 且 `verified=true`：TMF audit chain 通過驗證並且有進、出場。
- `completeness=partial` 且 `verified=false`：只有 Agent／Operation Log 觀察，或只
  有進場；缺少的價格、費用、損益與結果保持 JSON `null`。

`/history/performance` 的統計只使用 complete round trip。`win_rate` 是 0–1 的
比例，`realized_drawdown_twd`／`max_realized_drawdown_twd` 只代表已保存的 realized
P&L 線的回撤，不是帳戶權益回撤。正式 account equity、cash、百分比報酬、Sharpe
與 account max drawdown 沒有現行 Evidence contract，因此不在 response 補造。
其中 `metrics.total_trades` 也只計 complete round trip；未完成觀察另列在
`partial_records`，而 `/history/trades` 的 `total_records` 仍包含所有可觀察列。
`current_unrealized_pnl_twd` 只有在範圍結束日就是目前台北日期、且存在可靠現行部位
mark 時才會有值；它不會被當成歷史每日損益。

所有歷史 response 都帶有 `data_status`（`complete`、`partial`、`empty`）、白話的
`data_message`、`missing_dates` 與 `unknown_fields`。`partial` 時仍可查看已驗證
部分，但必須把結果理解為「目前保存證據的子集合」。

歷史資料仍直接來自既有 Runtime SQLite 與 mode 過濾後的 Operation Log SQLite；
Dashboard 不建立第二套交易真相、不做 migration，也不寫入任何資料庫。

`/trades` 回傳指定 trading date 的成交，依最新時間在前排序；`limit` 範圍為 1–100，省略時為 20。`total_trades` 是該日可靠成交總數，不受頁面顯示的 `limit` 截斷影響。

### Today status

`status` 只會在已有足夠證據時回傳：

- `completed`：已保存安全完成／平倉且對帳結果。
- `holding`：目前可觀察到非零部位；方向在 `position.direction`。
- `long`／`short`：已保存進場意圖，但尚未有可靠非零部位觀察。
- `cash`：已保存 cash／flat 結果或可靠零部位觀察。

若沒有任何可用證據，`status` 為 `null`，不把「沒有資料」猜成 cash。`status_source` 會指出 `runtime_evidence`、`operation_log`、`decision` 或 `unknown`。

### P&L 語意

- `today_realized_pnl_twd` 是指定交易日所有已驗證 exit audit 的 `realized_pnl_delta_twd` 總和，尚未扣費。
- `today_fees_twd` 與 `cumulative_fees_twd` 是 audit 中保存的費用總和。
- `today_net_pnl_twd` 是 realized − fees + 當下可驗證 unrealized。
- `cumulative_pnl_twd` 是歷史 realized − fees + 當下可驗證 unrealized。

## 目前可顯示與 UNKNOWN

### 已可顯示

- Paper／Live 固定 mode 標籤與交易日期。
- 已驗證 TMF audit 的 long／short、口數、entry、最新 snapshot mark、unrealized P&L、realized P&L、費用與成交時間。
- Agent Paper 已保存的 decision、gap check、Risk、order／broker stage、EOD／reconcile observation。
- 依 `Decision → Gap Check → Risk → Order → Fill → Exit → EOD → Reconcile` 的標準 stage timeline；`missing_stages` 讓 UI 區分 cash 日的合理缺項與資料缺口。
- SQLite integrity／Runtime event hash chain、open alert、failed-closed 與資料來源缺失的簡化 `normal`／`warning`。

### 目前仍 UNKNOWN

- Agent Paper 現行 `paper.agent_session.state`／Operation Log 沒有持久保存 fill price、fee、realized P&L 或 mark price，因此 `/pnl` 與 Position 的相關欄位會是 `null`。
- TMF audit record 沒有保存明確 contract；可知道 product 是 TMF，但 `position.contract`／`trade.contract` 仍是 `null`。Agent Operation Log 偶爾有 `TMFR1` opening observation，僅在該觀察存在時填入。
- Protective stop price 未存在可靠的現行 read source，`stop_price_twd` 保持 `null`。
- Cash balance／可用現金不是現有 audit contract 的欄位；Dashboard 不以 equity 或 margin 反推 cash。
- 不把 CloudWatch、systemd、Host Broker 或 AWS service health 擴成 v1 Dashboard；system status 只反映本地 SQLite／Evidence／Operation Log 的簡化結果。
- Live skeleton 若沒有自己的 Runtime SQLite Evidence，會清楚標成 `live` 並回傳 `warning`／UNKNOWN，不讀取 Paper DB。

後續若要補齊上述欄位，應先在交易核心建立最小、append-only、mode-separated 的正式 Evidence contract，再由本 read-model 讀取；不應由 Dashboard 自己猜測或複製交易狀態。
