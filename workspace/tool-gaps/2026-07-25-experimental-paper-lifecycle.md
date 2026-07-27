---
tool_gap_id: experimental-paper-lifecycle-20260725
created_at: 2026-07-25T09:26:00+08:00
reported_by: Portfolio Agent
task_id: agent-autonomy-mandate-2.0-implementation
status: resolved
severity: blocking_fast_paper
---

# 缺少Experimental Paper生命週期

## 缺少能力

現有Strategy CLI只允許`idea → backtested → validated_candidate`，Paper訊號只接受`paper`以上狀態；Risk Policy也不接受`experimental_paper`。因此無法忠實執行Mandate 2.0的Agent自主Paper權限。

## 所需CLI契約

- 新增`experimental_paper`生命週期，與正式Live資格完全分離。
- Strategy Tool只驗證Agent Qualification引用的成功Backtest、完整性、現實成本、實際商品帳戶風險、Context及Mandate證據，不自行選策略。
- `backtested`或`validated_candidate`可由Agent啟用`experimental_paper`；已`rejected`或`needs_revision`不得啟用。
- `experimental_paper`可產生`purpose=paper` Signal及Portfolio Proposal，但仍須Risk Tool、Execution Authorization與Broker Tool。
- Experimental Paper不得產生Live Signal，也不得升級Live。
- Agent可自主暫停或淘汰Experimental Paper，所有變更不可覆寫並保留理由。

## 邊界

本Tool Gap不授權任何委託。平台任務完成並通過測試後，仍須另建Paper Context與策略Qualification，才能由Agent啟動Paper。

## 解決紀錄

- Strategy CLI已新增`activate-experimental`與`deactivate-experimental`，驗證Agent Qualification及不可變來源證據。
- Strategy Paper Signal接受`experimental_paper`，但Live仍拒絕。
- Risk Policy 1.3接受Experimental Paper並保留原積極型絕對上限。
- Policy 1.3允許Agent決定週末持倉，但必須同時通過隔夜壓力證據。
- TMF日內壓力測試已使用明確契約OHLC模擬同日停損，零隔夜策略不套用隔夜緩衝。
- Strategy、Risk、Portfolio與Broker相關測試通過。
- `tmf-prior-day-carry-intraday 0.1.0`已由CLI進入`experimental_paper`；沒有建立委託或Live資格。
