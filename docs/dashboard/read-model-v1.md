# Dashboard Read Model v1

## 範圍

`internal/dashboard` 是 Paper／Live 的唯讀 observability seam。它不建立交易狀態副本、不執行 migration，也不呼叫 Strategy、Risk、Broker、Shioaji 或任何控制命令。每個 `Reader` 建立時固定一個 `mode`（`paper` 或 `live`）與一組 SQLite 路徑；HTTP request 不能切換 mode。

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

`Handler(reader)` 僅接受 `GET`。所有 response 都包含：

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
