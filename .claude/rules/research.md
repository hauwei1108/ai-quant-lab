---
paths:
  - "tools/backtest/**"
  - "tools/strategy/**"
  - "tools/market/**"
  - "workspace/research/**"
  - "workspace/validation/**"
  - "workspace/backtests/**"
  - "strategies/library/**"
---

# 研究、回測與驗證

- 本機探索與 Development 結果的權限邊界（本機只供探索與淘汰、正式候選在 Paper 主機的 Development 環境凍結重跑；2026-10-22 前的 AWS Development 證據照舊有效）見 `strategy-research` skill 的「升級邊界」；試驗紀錄與歷史缺口的揭露見該 skill 的 `references/trials.md`。
- 停止條件在開跑前寫下。沒有新樣本可以驗證時，結論是等待或淘汰；不得為了找到正結果無限探索，也不得在事前標準失敗後調參重開。
- 只驗證策略實際的 Signal、Execution、Holding、Exit Exposure。純日盤歸零策略不需要夜盤 Evidence；跨夜、跨午夜、休市或週末持倉的策略，才需要相應的跳空、流動性、成本、保證金、監控、停損不可執行區間與 Broker 退出證據。平台宣稱支援的 Session 能力在平台的 Operational Release 驗證，不得反過來阻塞沒有該 Exposure 的策略。
- 樣本新舊分工見 `rules/research-sample-recency.md`；生命週期見 `rules/strategy-lifecycle.md`。活動 Validation Policy 由 `rules/active-validation-policy.yaml` 選取；新的 Validation Plan 一律寫活動版本（`backtest validate` 接受 2.0.0 與 2.1.0，其他版本回 `validation_policy_unsupported`，不得改寫 Plan 版本繞過）。
- 行情資料只經 `market` CLI 取得。`tools/market` 的 Shioaji 只能是唯讀行情 Session，不得下單。
- 單次回測產生的 `workspace/backtests/runs/*.json` 不因產生就提交；已被 `strategies/state/` 引用為策略證據的檔案保留。
- 研究流程見 `strategy-research` skill；Validation 與 Qualification 的證據判斷交給 `strategy-validator` 子 Agent。正式 Strategy Qualification 的獨立檢查對照見 `paper-ops`；寫程式那個 session 以外的檢查只用於 Live 相關判斷。
