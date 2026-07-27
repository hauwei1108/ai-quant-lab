---
decision_id: tmf-price-shock-intraday-reversal-research-selection-20260727
created_at: 2026-07-27T13:28:36+08:00
owner: AI Hedge Fund Manager
status: approved
decision_type: research_candidate_selection
impact_scan_status: completed
unresolved_items: 0
---

# TMF 價格衝擊日內反轉研究候選選擇

## 決定

在查看新 Engine 的任何回測結果前，事前選定：

- Strategy：`tmf-prior-day-price-shock-intraday-reversal 0.1.0`
- Engine：`tx-prior-day-price-shock-intraday-reversal`
- 角色：`regime_specialist`
- 適用行情：`Bull × Normal/High`
- 執行：前一完整日盤訊號、次一完整日盤反向 open-to-close、收盤歸零

## 選擇理由

- 價格衝擊與期限結構 Carry 的訊號來源及經濟機制不同，可提供真正的策略家族分散。
- 既有 TMF 歷史 Regime 證據有 `Bull × High` 135 筆及 `Bull × Normal` 25 筆；`Sideway × Low/Normal` 為 0，不適合再次建立無覆蓋 Candidate。
- 一口 TMF 符合 20 萬元帳戶尺度，且 Engine 已具固定契約、到期安全、EOD-flat、無未來資料與 Signal Runtime。
- 行為假設可明確否證：極端日內報酬與相對 ATR 波幅若只是持續資訊而不是暫時流動性衝擊，次日反向結果會在成本後失敗。

## 事前邊界

- 基準固定為 126 個衝擊參考觀察、85% 衝擊分位、20 日前期 ATR、真實波幅／ATR 至少 1.0、到期安全距離 2 個交易日、每單邊 4 點成本。
- 只有基準完整性、正向整體優勢、最低活動及雙向證據先通過，才執行事前凍結的成本與單因子鄰域。
- 不要求每年或每個窗口都獲利；不得在看結果後改 Regime、假設、參數空間或門檻救回本版。
- Research Agent 已看過全部 Library 與相同歷史摘要，本版為 `prospective_required`，不得呼叫正式歷史 Validation 或宣稱獨立 OOS。
- 本決定不修改目前 Carry Experimental Paper、Context、Risk、Broker、Automation、資金或 Live 權限。

## 決策影響掃描

- 掃描：`workspace/decision-impact-scans/price-shock-research-selection-20260727.yaml`
- 第一次掃描需要同步7項；Research、Candidate、Backtest、Observation、Handoff、Run、Qualification準備、測試、Audit與第二次掃描均已完成。
- 第二次掃描未發現新項目，未處理項目為0。

## 人類授權來源

本研究工作位於使用者已啟動的持續 Goal 範圍內；人類先前批准新 Engine 的 A 只授權 Tool 開發，本 Candidate 是否合格仍由 Research、Backtest 與 Validation Gate 決定。
