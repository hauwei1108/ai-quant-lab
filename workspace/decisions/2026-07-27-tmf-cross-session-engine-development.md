---
decision_id: tmf-cross-session-engine-development-20260727
created_at: 2026-07-27T23:44:00+08:00
owner: AI Hedge Fund Manager
status: approved
decision_type: platform_tool_gap_resolution
impact_scan_status: completed
unresolved_items: 0
---

# 建立TMF價格衝擊跨Session Engine

## 人類決定

AI Hedge Fund Manager以Goal明確要求繼續完成跨Session策略，因此批准解決Research Agent已記錄的Engine Tool Gap，並在不改變既有05:00歸零策略的前提下，建立獨立CLI Engine。

## 完成內容

- Engine：`tx-day-price-shock-cross-session-reversal` 1.20.0
- Fingerprint：`11e327d7f71708eb236492d1dc4475f5befe0ec67edd4de3e902f5d6d75e79c8`
- 夜盤15:00進場，跨越05:00至08:45閉市區間，最晚下一完整日盤13:45歸零。
- 閉市跳空穿越停損時以下一日盤open保守成交。
- 週末、長假、換月、到期不安全、契約不一致及缺價均fail-closed或維持現金。
- Signal Runtime不讀未來執行價格。

## 權限邊界

本決定只建立Tool能力，不建立Candidate、Paper、Risk、Broker或Live權限。策略仍須重新走Research、Backtest、Validation與Qualification。

## 決策影響掃描

- 初次掃描：`workspace/decision-impact-scans/tmf-cross-session-engine-development-20260727-initial.yaml`
- 完成掃描：`workspace/decision-impact-scans/tmf-cross-session-engine-development-20260727-final.yaml`
- 未處理項目：0
