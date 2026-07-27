---
gap_id: backtest-tx-high-volatility-breakout-0.1.0
created_at: 2026-07-24T00:50:00+08:00
reported_by: Research Agent
workflow: workflows/research/strategy-pipeline.md
step: Research Agent 交付 Backtest Agent
status: resolved
---

# 缺少的 Tool 能力

Backtest Engine 1.5.0 的 `supported_strategies` 不含 `tx-high-volatility-breakout`，也未提供可稽核的 Donchian、ATR 追蹤狀態與高波動 Breakout 統計。

## 需要的 CLI 契約

既有 `backtest run --strategy <id> --version <version> --config <file>` 介面應保持不變，新增策略 Config 欄位：

- `entry_lookback`
- `exit_lookback`
- `atr_lookback`
- `atr_stop_multiple`
- `max_holding_days`
- 共用的 session、evaluation period、成本、點值與 annualization 欄位

Run 結果除共用績效外，須提供：

- Bull×High 多單及 Bear×High 空單的完整往返交易數與績效
- 禁止及 uncertain Regime 曝險
- entry breakout、exit channel、ATR stop、max hold、regime exit 的事件與退出原因
- 失敗突破比例、平均持有期、各 Walk Forward 時間窗活動
- 使用的 OHLC 主力序列證據與無未來資料檢查

## 為何阻塞

Research Agent 不得直接回測，且投資作業不得直接匯入 Python 或呼叫資料 API。現有 CLI 無法忠實執行已登錄的策略契約。

## 不可採用的繞過方式

- 不得臨時寫 Notebook 或 Python 腳本產生績效。
- 不得用收盤價近似 high、low 後宣稱是 Donchian 策略。
- 不得移除樣本較少的方向、期間或較差參數。
- 不得由 Research Agent 自行修改 Backtest Tool。

## 建議建立順序

1. 人類批准進入平台開發模式。
2. 先固定 Backtest Config 與輸出 Schema。
3. 實作 OHLC 主力序列、Donchian、ATR 與持倉狀態機。
4. 加入無未來資料、Regime 權限、退出原因與多空統計測試。
5. 回到投資團隊，由 Backtest Agent 建立並執行正式 Plan。

## 解決結果

2026-07-24 已完成 Backtest Engine 1.6.0：

- 主力序列保留 FinMind 真實 OHLC，缺值時 fail closed。
- Donchian 進出場通道排除訊號日。
- ATR 僅使用訊號日及以前資料。
- 實作 Bull×High 僅多、Bear×High 僅空的有狀態持倉與固定退出優先序。
- 逐日保存通道、ATR、追蹤價、停損價、Regime 與事件。
- 保存完整往返、多空損益、失敗突破、退出原因與 OHLC 證據。
- 新增 6 項策略專屬測試與 1 項 Validation 聚合活動／方向門檻測試；Backtest 測試 27/27、全平台測試 83/83。

Tool 只提供確定性回測能力，未修改 Candidate、Validation Policy 或策略生命週期。
