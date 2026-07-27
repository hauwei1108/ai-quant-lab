# 夜盤 Validation／Portfolio → Paper 營運團隊交接

## 執行週期與範圍

- 建置與資格日：2026-07-27
- 第一個完整夜盤 Experimental Paper 交易日：2026-07-28
- 盤前：14:15
- 進場閘門：15:00
- 強制歸零：最晚次曆日 05:00；04:55 啟動關閉流程
- 結算與 Review：次曆日 05:10
- 模式：僅限 Paper，Live 與真實資金維持關閉

## 來源與接收角色

- 來源：Research Agent、Backtest Agent、Validation Agent、Portfolio Agent
- 接收：Memory、Market、Portfolio、Risk、Execution、Review Agent

## 固定輸入

- Context：`workspace/context/experimental-paper-tmf-night-1.0.0.yaml`
  - SHA-256：`45cb77fe73ab39624d8c9d9247628278761caa83b235dac82e0bc4a4737f2393`
- Protocol：`workspace/observations/protocols/tmf-night-price-shock-experimental-paper-v1.yaml`
  - SHA-256：`f0bd8cfb14dca456d1556558aa919fb5a8f9736ae487d2f10fa5c555d4f59578`
- Strategy State：`strategies/state/tmf-day-price-shock-night-reversal/0.1.0.json`
  - SHA-256：`519f231e69f1ed4b1c6d71d5b475820472207a3c9b3ce5d81d77938722211512`
- Qualification：`workspace/validation/experimental-paper/tmf-day-price-shock-night-reversal-0.1.0.yaml`
  - SHA-256：`8495b5cc1e17918ca814b4a5bc8d2bc4d362f43d631d3b3885a8019be3265fd1`
- Paper Policy：`rules/paper-broker-policy-tmf-1.2.0.yaml`
  - SHA-256：`a09e17818496e5d22a5ee98bcf621dbfa033a70355ad34f87df4d713f40961f2`
- Execution Profile：`rules/execution-profiles/tmf-night-direct-1.0.0.yaml`
  - SHA-256：`de51539bb145e467fe737ea18ed9ef044939c6235c15f022822847919d0351d9`

## 夜盤每日決策

1. Market Agent 只讀取已完整結束的日盤，夜盤進場前不得讀取當晚未來成交價。
2. Strategy Runtime 以凍結的 `tx-day-price-shock-night-reversal` Engine 產生 `long`、`short` 或 `flat`。
3. `flat` 不建立 Proposal、不呼叫 Risk、不登入券商，也不啟動五分鐘曝險監控。
4. 非 `flat` 時，Portfolio Agent 先取得日盤與夜盤合併的 20 萬元 Paper 帳戶 Snapshot；日盤 Context 若仍有委託或部位，夜盤不得增加風險。
5. Risk Tool 通過後，Execution Agent 才能透過 Broker Tool 建立 Paper 委託；全帳戶最多一口 TMF。
6. 有 submitted 委託或開放部位時才啟動五分鐘監控；部位與委託均歸零後立即暫停。
7. 04:55 先執行停損檢查，再執行 `paper-close-session`；05:00 後以完整夜盤行情核對，任何殘留曝險均為重大異常。

## 已知限制

- 歷史資料只作探索，不能宣稱獨立樣本外證據。
- 基準回測空方 18 筆合計為負 1,429 點；Paper 必須分方向 Review，不得事後刪除空方規則。
- 夜盤日線 OHLC 無法辨識盤中停損與收盤的精確先後，Risk Stress 使用保守路徑。
- 夜盤開、收盤價不是保證成交價；Paper 必須累積滑價、未成交、強制歸零與對帳證據。
- 不批准跨 05:00、跨夜盤或週末持倉。

## 人類批准

- 執行 Experimental Paper：已由使用者批准。
- 首次 Live、實際入金、開放跨 Session／週末曝險：仍需使用者另行明確批准。

