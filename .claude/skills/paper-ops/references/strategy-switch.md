# Paper 策略切換

Owner 要求更換、加入、停用 Paper 策略，或指定某天不交易時使用。回報一律使用 SKILL.md 的四階狀態。

## 1. 先做最短可行性比對

大量實作、長測試或部署前，逐項比對候選與目前活動狀態。既有 Evidence 可用就沿用，不重驗：

- **候選版本**：策略 ID 與版本；Signal、Entry、Exit、參數、成本與樣本切分是否已凍結並有 Development 凍結重跑的研究准入。
- **必要資料**：來源、時段與完整性；共用 Regime 資料與候選專用資料分開檢查。
- **Signal／進場接線**：活動 Context、Program 與 roster 是否已綁定此版本。
- **成本、Risk 與退出規則**：口數、損失硬上限、每日歸零與停損是否沿用已批准邊界。
- **正式切換入口**：屬於下表哪一種。

集中指出真正阻擋切換的缺口。需要 Owner 決定的差異立即提出（白話、一次一題），只等待相依部分；不以旁支修復填滿等待時間。

## 2. 切換類型與入口

| 類型 | 入口 | 分流 |
| --- | --- | --- |
| 某交易日整天不交易（cash） | Agent 經指令單執行 `select-strategy <請求>`（Owner 也可在主機執行 `aiql-agent-paper select-strategy <請求>`）：`selection_mode` 為 `manual`、策略為 `cash`、目標 `trial_date`（只評估單一策略或交回名單的模式已退役，會被拒絕）。只寫 SQLite，不部署、不停排程；須在當日 08:15 訊號前寫入 | 只降低風險；Agent 經指令單執行並回報 |
| 名單新增同能力策略（TMF 日盤、相同硬上限） | 依 `rules/experimental-paper-fast-path.md`「開盤前由 Agent 選策略的模式」全部條件；單日 Trial 已退役，新策略直接加入名單。第 2 批驗收之前不加新策略、不改策略參數，除非 Owner 當次明說（`workspace/decisions/2026-11-12-paper-stage-agent-authority.md` 第六節第 4 條） | 快速通道；只有交易 Runtime Source 改變才重建 image |
| 新 Runtime 或新 Program 版本 | Owner 的 `/deploy`，或 Paper 階段符合 `workspace/decisions/2026-11-12-paper-stage-agent-authority.md` 第一節第 3 項條件時由 Agent 自己換版（建置映像（研究機 `build-paper` → `import-release`，或本機） → `prepare-daily` → `migrate-daily`） | SKILL.md 的計畫性暫停與同任務恢復適用 |
| 增加商品／Session、提高硬上限、允許盤中換策略、改變 Risk／Broker／Execution 行為 | 不在本文件處理 | 完整 Operational Release，見 [operational-release.md](operational-release.md) |

入口參數與時點以 `docs/operations/paper-host.md` 為準。盤中不得換策略，只能維持原決定或降低風險至歸零。

## 3. 驗證

- **配置與接線已驗證**：活動 Context／Program 綁定的策略 ID 與版本、exact image 與 roster 都和指定對象一致；必要時完成同 Runtime 零委託演練。
- **已實際啟動**：正式排程在交易日實際觸發，SQLite 紀錄的選擇（或 manual 指定）就是指定策略與版本。
- **完整交易日已完成**：該交易日依 [end-to-end-chain.md](end-to-end-chain.md) 逐項判定，安全收盤且零部位。沒有成交時，委託與成交層標 `not_observed`。
- 每天至少要有 Regime、選定策略、未選其他候選的原因、是否交易、損益、收盤是否零部位及問題的紀錄（fast-path 名單模式第 6 項）。

舊策略健康、舊交易日的結果，或只修改了設定，都不能代替新策略的驗證。
