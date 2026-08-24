# Tool Gap：Bear 融資去槓桿事件次數檢查

狀態：`resolved_2026-08-24`

## 白話說明

FinMind 的近期融資資料已由 Market CLI 下載並封存，但目前 Backtest CLI 只會計算先前已拒絕的
「融資單日極端增加」規則，不會計算本輪固定的「五日持續下降」規則。Research Agent 不得直接
讀取 Snapshot 或寫臨時計算程式繞過正式 CLI，所以現在還不能回答實際有幾次訊號。

## 原生缺口證據

2026-08-24 15:00:06+08:00 以凍結 Candidate 與近期 pre-holdout config 執行正式
`backtest coverage`；run `b62081842c73427ebd0177844b319284` 在任何事件計數或績效以前回覆
`research_coverage_engine_invalid`。因此目前沒有事件數、沒有損益，也沒有 Strategy Library 或
Paper 效果。

## 所需最小能力

- 新增 Coverage-only Engine：`tx-taiwan-total-margin-deleveraging-bear-continuation-intraday`。
- 只接受已固定的五日規則：目前餘額低於五個合格觀察日前，且最近五次日變化至少三次為負。
- 只在 prior-completed Bear 計算次一完整 TX 日盤做空機會；Bull、Sideway、uncertain 固定現金。
- 驗證融資會計恆等式、未來資料不變性、明確契約、換月、到期安全、四日以上日期缺口與日盤歸零。
- 分別回報 2005–2018、2019–2022、2023–2025-08-19 的事件數與完整性；不計算績效。

## 邊界

- 唯一資料入口是既有 Market CLI immutable Snapshot 與 TX／Regime／Product Spec。
- 不新增 Provider、Secret、帳戶查詢或資料庫直讀。
- 不搜尋參數、不改五日／三次規則、不反向、不擴張 Regime。
- 不支援 `backtest run` 或 `signal`；只有 Coverage 通過後才另行交接 Backtest Agent。
- Research only；不影響 Experimental Paper、Risk、Broker、Automation、Deployment 或 Live。
- 最後封存的 2025-08-20 至 2026-08-19 不得讀取。

## 完成條件

1. 公開 `backtest coverage` seam 以 red → green 測試驗證，不測私有函式。
2. 只輸出事件數、窗口分解與完整性，不包含 PnL、Sharpe、勝率或任何績效指標。
3. 舊樣本至少 120 次、兩段近期各至少 40 次且近期合計至少 120 次，才允許交接績效回測。
4. 任一 Coverage Gate 失敗便正式淘汰本規則，不降低門檻救援。

## 解決結果

使用者批准後，Backtest 1.68.0 已在公開 `backtest coverage` seam 支援凍結的五日融資收縮規則，
保持 Coverage-only，沒有 `run`、Signal 或交易能力。公開 CLI 測試先以
`research_coverage_engine_invalid` 失敗，新增最小能力後通過，並證明只輸出事件數、不產生績效。

2026-08-24 15:08:09+08:00 對 2019-01-02 至 2025-08-19 的 pre-holdout 資料執行正式 Coverage：
共 95 個可執行 Bear 空方事件；2019–2022 有 75 個，2023–2025-08-19 有 20 個。事前門檻是總數
120、每段至少 40，因此 `coverage_insufficient`。Artifact：`coverage/recent-pre-holdout.json`，
SHA-256 `70fba0b425c1115f58b06a6d964503437400857d3bf111a0e671bd7afa4c09ba`。

Coverage 已否證本候選的近期可驗證性；沒有執行績效回測，沒有打開 2025-08-20 之後的 final
holdout，也沒有 Strategy Library、Experimental Paper、Risk、Broker、Automation、Deployment 或
Live 效果。
