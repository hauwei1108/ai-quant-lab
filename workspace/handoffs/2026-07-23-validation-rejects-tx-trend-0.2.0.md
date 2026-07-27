---
handoff_id: validation-rejects-tx-trend-020-20260723
task_id: tx-regime-aware-research-2026-07-23
cycle_date: 2026-07-23
created_at: 2026-07-23T23:38:00+08:00
from_agent: Validation Agent
to_agent: Research Agent
status: rejected
requires_human_approval: false
---

# TX Regime-aware Trend Following 0.2.0 驗證拒絕

## 結論

Validation ID `val-8348051ca26fcc2770c4` 判定 `rejected`。策略保持 `backtested`，不可進入 Portfolio、Paper 或 Live。

## 通過的結構控制

- 四個時間窗的禁止 Regime 曝險均為 0。
- 四個時間窗的 uncertain Regime 曝險均為 0。
- 每個時間窗都有足夠適用 Regime 觀察數及訊號切換。

## 失敗的投資證據

- 2011–2014、2015–2018、2019–2022 的總報酬與 Sharpe 均未達門檻。
- 2015–2018 與 2019–2022 的最大回撤亦失敗。
- 三組參數完整期間總報酬全數為負。
- 單邊成本提高至 8 點後總報酬為 -20.32%。
- 完整期間只有 `Bull|High` 明顯正向；`Bear|High` 與 `Bull|Normal` 為主要失效狀態，顯示績效高度依賴特定 Regime。

## 研究含義

二維 Regime 決策與現金退路的治理架構可正常運作，但 `tx-daily-two-dimensional` 1.0.0 與 20/60 趨勢訊號的這個配對未獲歷史證據支持。

## 下一步

不得調整 0.2.0 使其過關。若要研究不同 Regime 定義、降低切換頻率、拆分多空策略或改用其他策略族群，必須提出新的可否證假設與新版本。
