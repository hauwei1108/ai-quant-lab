---
gap_id: research-session-intersection-coverage-20260729
created_at: 2026-07-29T21:50:00+08:00
reported_by: Platform Agent
workflow: workflows/research/autonomous-funnel.md
step: Candidate 登錄前 Coverage
status: open
severity: high
---

# 夜盤與跨 Session 的資料交集 Coverage CLI

## 需要的 CLI 契約

`backtest coverage` 需要新版本的 Session-aware Coverage 契約：對每個 Candidate 明確計算
「訊號 Session × 實際執行 Session × 同一明確契約 × 必要 OHLC／結算欄位 × 交易日曆／
到期安全／持倉規則」的可執行觀察交集，並以不可變 Evidence 綁定 `strategy register`。

至少必須支援：

- 日盤訊號、同交易日夜盤 15:00 至次日 05:00 的執行與歸零。
- 日盤訊號、夜盤至下一完整日盤的跨 Session 持倉、跳空與下一日盤歸零。
- 缺少夜盤價格、契約不一致、休市／週末／到期不安全或交易日映射不成立時，該觀察不得計入。

## 為何阻塞

現行 Coverage 只計日盤 Regime。它不能證明夜盤或跨 Session 策略有同一明確契約、可用價格
及可執行路徑；將日盤計數當作夜盤資格會重演靜默縮減 Session 的治理錯誤。

因此目前 Tool 已 fail closed：夜盤與跨 Session Engine 會回傳
`research_coverage_session_intersection_unsupported`，不能登錄 Candidate 或啟動完整回測。

## 不可採用的繞過方式

- 不得把日盤 Regime 觀察數寫進夜盤／跨 Session Candidate 的 Evidence。
- 不得降低 12 個觀察門檻、手工偽造 Coverage Artifact，或在 Research Agent 外直接登錄。
- 不得以現有 Engine 可回測就宣稱它已通過夜盤資料 Coverage；回測能力與 Candidate 登錄前的
  資料交集資格是不同 Gate。

## 建議建立順序

1. 先定義 Schema v6 Candidate／Coverage Artifact 與 CLI 輸入輸出契約，保留 v5 歷史可讀。
2. 重用既有 Engine 的明確契約、交易日映射與到期安全邏輯，計算交集而非另寫一套策略判斷。
3. 加入有效交集、缺夜盤價格、契約不一致、跨午夜、週末與到期日的確定性測試。
4. 由 Strategy CLI 驗證 Artifact 的 Session Coverage、Candidate Profile 與雜湊，再更新 Research
   Workflow／Context／Registry、執行完整回歸、Preflight、Audit 與 Decision Impact 固定點。
