# 大戶撤退擴散 Coverage／Backtest 能力

狀態：`coverage_resolved_run_short_circuited`

## Gap

Market CLI 已能以不可變 Snapshot 提供每週四碼證券大戶持股比例，但 `backtest health` 1.64.0
沒有登錄能計算「相鄰週下降至少 0.5 個百分點的股票比例、prior-only 52 週 80% 門檻、Bear
Gate、最多持有 10 個交易日」的 Engine。Research Agent 不得直接讀 Snapshot、寫臨時計算程式或
呼叫 Provider API 來繞過 Backtest CLI。

## 所需最小公開 seam

- `backtest coverage --candidate ... --data TX --config ... --output ...`：只計算可執行 Coverage、
  不產生損益或訊號，並驗證週資料、TX 日線、Regime、明確契約與跨日持有交集。
- `backtest run --hypothesis-file ... --data TX --config ...`：只在 Coverage 通過且 Research Agent
  完成正式交接後，由 Backtest Agent執行凍結的確定性規則。
- Engine ID：`tx-taiwan-large-holder-exit-diffusion-multiday`。

## 邊界

- 唯一資料入口是 Market CLI 的 immutable `TAIWAN-FOUR-DIGIT-LARGE-HOLDER-SHARE` 與既有 TX、
  Regime、Product Spec；不新增 Provider、Secret 或帳戶查詢。
- 只支援本候選已固定的一組參數；不搜尋、不最佳化、不自動反向。
- Research only；無 Signal、Strategy Qualification、Paper、Risk、Broker、Automation、Deployment
  或 Live 效果。
- 本機結果只供探索與淘汰；任何升級仍須 AWS Development 以相同凍結契約重跑。

## 完成條件

1. 公開 Coverage 與 Run seam 以 red → green 測試驗證，不測私有函式。
2. 未來資料不變性、當週排除、資料 embargo、Bear-only、禁止 Regime 零曝險、單一持倉、同契約、
   到期安全、換約退出、訊號消失退出、十日上限、成本與樣本封存皆有固定測試。
3. 先只執行 Coverage；Coverage 達標後才由 Backtest Agent 開啟 pre-holdout 績效。
4. 最後 12 個月 Holdout 仍保持 sealed，直到所有 pre-holdout Gate 通過。

## 原生缺口證據

2026-08-24 10:27:38+08:00 以凍結 Candidate 與 baseline config 執行正式
`backtest coverage`；run `275cc88b4e67474c9e5fd6445fcf77d8` 在讀取資料、事件數或績效前回覆
`research_coverage_engine_invalid`。因此目前沒有 Coverage 結論、沒有交易筆數、沒有績效，也沒有
Strategy Library 或 Paper 效果。

## 解決結果

使用者批准最小 Research-only Backtest 能力後，Backtest 1.65.0 已透過公開
`backtest coverage` seam 支援不可變大戶持股 Snapshot、相鄰完整週交集、prior-only 門檻、兩天
embargo、Bear Gate、明確契約、到期安全、禁止重疊及完整退出計數。公開 seam 的 red → green 測試
未計算績效。

2026-08-24 11:03:33+08:00 以原 Candidate 與 baseline config 執行 Coverage，結果為
`coverage_insufficient`：442 個完整報告日形成 348 個合格相鄰週比較，322 個門檻已暖機觀察與
69 個大戶撤退事件，最後只有 3 筆完整非重疊 Bear 空單往返，recent OOS 2 只有 1 筆；事前門檻為
30 與 8。Artifact：`coverage/pre-holdout.json`，SHA-256
`ab5a2f7c46235dca0ae8604b606efa3bf1ed0b0d6b552c5d35d4eb5d0f1deeac`。

Coverage Gate 已確定失敗，所以依 Backtest Agent 的短路規則不實作也不開啟 Run seam、不計算成本或
損益、不打開 final holdout。Engine 保持 Coverage-only；這是樣本不足，不是 Edge 已被績效否證。
