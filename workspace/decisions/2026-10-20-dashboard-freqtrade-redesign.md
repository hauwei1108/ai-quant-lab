# Paper Dashboard 改版（FreqUI 風格）

本決定細化 `workspace/decisions/2026-08-28-readonly-web-dashboard.md`，不取代它；該文件的 Human Decision 1–7 全部繼續有效。

## 背景

2026-10-19 14:51 主機改規格重開後，`aiql-dashboard.service` 持續重啟失敗（issue #102）：

- 15:07 起 exit 1：runner 對已停止的 Paper 容器做 `docker exec`，在 `set -e` 下中止。
- 15:50 起 exit 125：推定為 Paper release 的 `docker image prune --all` 刪掉了 Dashboard image；因為 unit 有 `ProtectHome=true`，runner 也無法重新拉取。

Owner 決定不修舊版，直接改版。

## Owner 決定（2026-10-20，Claude Code session）

1. **只看不操作**：Owner 選擇「只看不操作」，不加入 FreqUI 的停止、強制平倉、強制進場等控制。Dashboard 維持 GET-only，停止與歸零繼續使用 `cloud-operations` 的既有入口。
2. **介面**：Owner 選擇「深色＋ECharts 圖表」：
   - 預設深色主題，另有亮色與跟隨系統；
   - 圖表使用 Apache ECharts，版面為固定的響應式格線，不可拖曳；
   - ECharts 是圖表函式庫，不是 UI 框架，符合 `.claude/rules/frontend.md`；版本固定並更新 lock 檔。
3. **配色**：Owner 選擇「台股：紅賺綠賠」。正負號另外標示，不只靠顏色區分。
4. **舊版不修**：Owner 選擇「直接改版」，並核准分階段方案（Phase 0、1a、1b、2a、2b、選做的 3），每個 Phase 各自開 PR 並各自走 dashboard-release。

## 部署行為（Phase 1a）

本節修正 runner 與 unit 的行為。兩者都隨 Dashboard image 發布，由 `aiql-host release-dashboard` 安裝；Host bundle 不變。

- **Paper 容器探測**：runner 先在 Paper 容器內以唯讀方式開一次 Runtime SQLite，讓 WAL 的 shared-memory 檔存在。這一步改為非致命：Paper 不在時記錄原因，Dashboard 照常啟動。
- **延後開啟資料庫**：Dashboard 啟動時若打不開 Runtime 資料庫，不再結束程式，而是之後再重試。
  - 打不開時 API 回 `dashboard_unavailable`，`/healthz` 的 `data_source=unavailable`。
  - 設定錯誤或 OAuth 無效時，仍然立即結束（fail closed）。
- **pin 容器**：runner 為 Dashboard image 保留一個從不啟動的容器 `aiql-dashboard-image-pin`（`--network none`），讓主機的 image prune 不會刪掉它。image 換版時一併更換。
- **不在 unit 內拉 image**：
  - unit 繼續保留 `ProtectHome=true`，執行期不嘗試 pull。
  - image 不在本機時，以主機已能分類的訊息結束，由下一次 dashboard release 以 root 重新拉取。
- **設定掛載**：`configuration-mounts` 失敗改為非致命。runner 改傳 `AIQL_DASHBOARD_CONFIGURATION=unavailable`，`/healthz` 回報 `configuration`；策略頁此時回 `dashboard_unavailable`，不顯示 image 內可能與 Paper 不同的策略狀態。
- **重啟節奏**：不設重啟上限（`[Unit]` 的 `StartLimitIntervalSec=0`），失敗後每 30 秒重試一次。設上限的話，一旦觸發，下一次 release 的 restart 會在時間窗內被拒（`release_dashboard` 不執行 `reset-failed`），所以不設。原本寫在 `[Service]` 的上限本來就沒有生效。
- **不變的部分**：
  - 唯讀掛載、`--read-only`、`--cap-drop ALL`、資源上限；
  - 不掛 Broker socket；
  - OAuth 秘密只經 stdin 傳入；
  - 只監聽 `127.0.0.1:8088` 與既有 Cloudflare Tunnel，不新增 inbound。

## 不包含

- 控制按鈕或任何寫入路由。
- 可拖曳的版面。
- 修改 Host bundle（journal 分類、status 欄位、prune 排除）。
- 常駐持有 Runtime SQLite 連線的主機程序。
- 1 分鐘 mark 的持久化。
- 盤中 K 線。

## 完成與驗證

完成條件與各 Phase 範圍以本 session 核准的方案為準：

- 正式環境兩次 `status` 至少相隔 30 分鐘，`active_enter` 不變，且 `aiql-dashboard-health status=ok`。
- `/healthz` 回報 `data_source=available`，也就是 Dashboard 真的讀得到資料。只看 `status=ok` 不夠，因為資料庫讀不到時 status 仍然是 ok。
- 下一次 Paper release 之後仍然健康；在那之前記為 `not_observed`。
- 唯讀與 CSP 不變。
- 首頁順序依 2026-08-28 決定 5。

Phase 1a 與 2a 在回報完成前執行 `safety-reviewer`。
