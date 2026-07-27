---
decision_id: portfolio-compare-development-approved-20260727
created_at: 2026-07-27T13:42:00+08:00
owner: AI Hedge Fund Manager
status: approved
decision_type: platform_tool_development
impact_scan_status: completed
unresolved_items: 0
---

# 多策略歷史比較 CLI 開發批准

## 人類決定

使用者以「A」明確批准開發`backtest portfolio-compare`，用來完成 Carry 與價格衝擊反轉策略的歷史重疊及合併帳戶風險 Tool Gate。

## 邊界

- Tool 只驗證與計算，不替 Portfolio Agent 選策略、資金或下單。
- 所有輸入必須是 Repository 內不可變 Backtest Run 與事前凍結 Plan，且綁定 SHA-256。
- 缺日、日期重複、商品／Market／Regime／Product Spec 不一致、隔夜曝險、收盤未平倉、重疊時契約不一致或超過一口上限，一律 fail-closed。
- 不提供事後最佳路徑、每日挑選較高獲利策略或其他使用未來資訊的情境。
- 本決定不修改活動 Paper Context、Selector、Automation、Risk、Broker、資金或 Live 權限。

## 決策影響掃描

- 掃描：`workspace/decision-impact-scans/portfolio-compare-development-approved-20260727.yaml`
- 契約、實作、Golden Tests、實際比較、203項Tool測試、Memory Audit、Repository Audit與第二次掃描均已完成；未處理影響項目為0。
