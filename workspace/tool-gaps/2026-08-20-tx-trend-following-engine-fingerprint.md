---
gap_id: tx-trend-following-engine-fingerprint
created_at: 2026-08-20T12:24:11+08:00
reported_by: Backtest Agent
workflow: weekly-prospective-regime-specialist-observation
step: pre-run-engine-identity-verification
status: open
---

# `tx-trend-following` 缺少前瞻觀察所需的 Engine Fingerprint

## 目前狀態

TMF 與 TX 的完整日資料已唯讀同步至 2026-08-19。保留中的
`tmf-bull-slow-dual-moving-average-regime-specialist@0.1.0` 應維持既有
20／120 日均線、20 個交易日最長持有、每邊 6 點成本及到期安全退出，只把尚未處理的
2026-08-14 至 2026-08-19 完整交易日加入前瞻觀察。

`backtest health` 顯示 `tx-trend-following` 可以回測，但不在
`fingerprint_supported_engines`。原生命令：

```text
backtest fingerprint --engine tx-trend-following
fingerprint_engine_unsupported: Engine尚未登錄Fingerprint契約
```

## 為何阻塞

每週前瞻觀察必須先證明這次執行的引擎行為與原先凍結的 Protocol 相同。普通歷史重跑只能證明
目前程式能產生結果，不能證明中途沒有改變均線、Regime、持有、換月、到期退出、成本或損益
計算。因此新增四個完整交易日目前不能被冒充為正式前瞻證據，也不能據此宣稱 TMF 已補足第
12 趟完整交易。

## 需要的最小修正

只為 `tx-trend-following` 登錄有界 Engine Fingerprint，固定真正影響其行為的實作元件、Regime
規格介面與 golden tests；不得把整個 `backtest.py` 或無關測試的雜湊放入指紋。指紋建立後，
以既有策略與不變參數建立前瞻 Protocol，再一次納入 2026-08-14 起所有尚未處理的完整交易日。

## 不可採用的繞過方式

- 不得把普通 `backtest run` 改名成前瞻觀察。
- 不得為了補第 12 趟而更改均線、持有天數、Regime、成本或到期規則。
- 不得因本缺口升級 Strategy、Experimental Paper、Risk、Broker 或 Live 權限。
