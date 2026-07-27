---
tool_gap_id: risk-layered-state-machine-1.2-20260725
created_at: 2026-07-25T02:41:00+08:00
reported_by: Risk Agent
status: resolved
severity: blocking_for_policy_activation
resolved_at: 2026-07-25T08:08:06+08:00
resolved_by: Platform Tool Developer
---

# Risk CLI 缺少積極型分層風險狀態機

## 已核准政策

Investment Mandate 1.2.0 已核准 5%、7.5%、10% 三層每日損失狀態，以及 10%、15%、20% 三層高水位回撤狀態。

## 現有能力限制

Risk CLI 1.1 只將每日損失與最大回撤視為單一通過／拒絕界線，尚不能：

- 在 5% 時只拒絕新風險但管理既有部位。
- 在 7.5% 時進入強制暫停並要求可成交時退出。
- 在 10% 時建立重大異常與人類重啟狀態。
- 在 15% 回撤時進入 de-risk 狀態。
- 驗證隔夜歷史最差損失乘以 1.25 的資格閘門。

## 影響

Risk Policy 1.2.0 目前只有契約，尚未啟用。任何 Paper、Simulation 或 Live 交易提案都不得以 1.2.0 名義核准。

## 解決條件

另行進入平台開發任務，先更新 Risk CLI 契約、狀態轉移、不可變 Decision Artifact、Monitor 行為與測試，再將政策標記為 active。

## 解決證據

- `risk evaluate` 已在5%單日損失時拒絕新倉但允許降低風險的平倉。
- `risk monitor` 已區分 `new_risk_blocked`、`forced_pause`、`de_risk` 與 `major_anomaly`。
- 15%回撤禁止增加風險，20%回撤維持人類重啟硬閘門。
- Policy 1.2 開倉必須明確聲明隔夜與週末屬性；隔夜開倉必須綁定同策略、同商品的合格 Risk Stress。
- `risk stress-backtest` 已加入1.25倍歷史最差損失緩衝與15%回撤降風險閘門。
- 22項 Risk CLI 測試通過。
- 真實既有 TX 回測映射 TMF 的 Policy 1.2 壓力測試已執行，正確拒絕不合格策略，沒有產生委託。
