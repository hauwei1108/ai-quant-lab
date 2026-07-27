---
decision_id: next-strategy-research-mandate-20260724
created_at: 2026-07-24T17:52:00+08:00
owner: AI Hedge Fund Manager
status: approved
decision_type: research_mandate
approved_at: 2026-07-24T17:55:00+08:00
approved_option: A
---

# 下一個台灣期貨策略研究授權

## 為何現在需要人類決策

平台已能安全完成 Market Regime、Portfolio 現金決策、Risk Monitor、永豐 Simulation 執行／取消／對帳與盤後 Audit，但 Strategy Library 沒有 `validated_candidate` 或 `paper` 策略。

繼續研究會決定新的策略機制、資料需求及 Platform Tool 投資方向；這屬於研究資源與策略任務範圍，不應由 Agent 默默擴張。

## 已知證據

- Trend Following 0.1.0／0.2.0：rejected。
- Sideway Mean Reversion 0.2.0：rejected。
- Sideway Confirmed Reversion 0.1.0：needs_revision，前瞻 Shadow 至少等待 252 個完整新交易日與 10 筆往返。
- High-Volatility Breakout 0.1.0：rejected；整體報酬與 Sharpe 硬性失敗。
- 目前 Regime：Bull × High，但沒有合格策略，因此 Portfolio 正確維持現金。

## 選項 A：日頻期限結構／Carry 研究（建議）

使用現有 FinMind 多契約日資料，研究近月與次近月期限結構、轉倉價差與後續期貨報酬的關係；先提出全新可否證 Candidate，再決定是否需要擴充 Backtest Tool。

優點：

- 與已失敗的趨勢、均值回歸及價格突破是不同經濟機制。
- 不需要新增資料供應商或 API 憑證。
- 可沿用日頻 Regime、Strategy Lifecycle、Validation 與 Simulation 安全鏈。

限制：

- 必須處理契約到期、流動性、轉倉與期限結構定義。
- 不保證能形成有效策略；Validation 仍可拒絕。

## 選項 B：盤中／分鐘資料研究

先擴充合法、可稽核的台指期盤中資料來源，再研究 Opening Range、日內動能或均值回歸。

影響：

- 需要你指定或批准新的資料來源、成本及使用權。
- Market、Backtest、儲存與品質檢查都需新增頻率維度。
- 工作量與資料治理風險明顯高於選項 A。

## 選項 C：暫停新策略研究

維持全現金，持續每日 Market／Risk／Audit 演練，等待 Confirmed Reversion Shadow 累積足夠前瞻資料。

影響：

- 不新增研究污染與平台範圍。
- 短期內不會有策略可申請 Paper。

## 建議決策

批准選項 A。它最符合目前「先驗證 Agent Investment Platform、避免不必要擴張」的原則，而且使用既有資料測試不同報酬來源。

此批准只授權研究、Tool Gap 評估、回測與 Validation；不批准 Paper、資金、風險限額或正式交易。

## 人類決策

使用者於 2026-07-24 明確選擇 `A`。

授權 Research Agent 以現有 FinMind 多契約日資料研究台指期近月與次近月的期限結構／Carry，並允許為此建立可稽核的 Market／Backtest CLI 契約、執行回測及 Validation。

本決策不授權：

- 將任何新策略升級至 `paper`。
- 建立投資組合、使用資金或改變風險限額。
- 呼叫 Risk Tool、Broker Tool 或進行任何模擬／正式委託。
