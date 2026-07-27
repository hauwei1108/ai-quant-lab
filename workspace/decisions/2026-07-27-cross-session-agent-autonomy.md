---
decision_id: cross-session-agent-autonomy-20260727
created_at: 2026-07-27T23:14:00+08:00
owner: AI Hedge Fund Manager
status: approved
decision_type: investment_mandate_authority_clarification
impact_scan_status: completed
unresolved_items: 0
supersedes:
  path: workspace/decisions/2026-07-27-tmf-night-experimental-paper-activated.md
  sha256: d1b77ed141c5ba684ecc7e898789a09d20f74f187b96bb63473d4055319f1a15
---

# 跨 Session 持倉改由 Agent 自主決定

## 人類決定

AI Hedge Fund Manager明確授權：隔夜、跨日盤與夜盤，以及週末持倉，由Agent依策略證據、資金與Risk Tool自主決定，不再逐筆或逐策略要求人類批准。

本決定取代先前夜盤啟用Decision中「跨Session曝險仍需使用者另行批准」的條款。先前夜盤作業線、策略資格、排程及其他安全條款全部保留。

## 自主決策條件

Agent只有在下列條件全部成立時，才能使用跨Session持倉：

1. 策略版本明確定義持有期間、跨越的Session、週末規則及退出條件。
2. 對應Session資料、回測、成本、跳空、流動性及停損不可執行區間已驗證。
3. 20萬元帳戶的保證金、回撤與壓力測試通過。
4. 持倉期間監控、異常通知、Broker退出與對帳能力可用。
5. 活動Context明確允許，且Risk Tool通過；Risk拒絕不可覆寫。

資格只屬於該策略版本，不得借給其他策略。

## 目前夜盤策略

`tmf-day-price-shock-night-reversal 0.1.0`沒有跨Session資格，其Strategy、Context 1.0.0、Execution Profile與Paper Broker Policy都要求05:00前歸零。因此：

- 明日既有夜盤Automation完全不變。
- 04:55仍執行強制平倉。
- 05:00後仍不得持有部位。
- 若要研究跨Session版本，必須建立新策略版本並重新回測、Validation及Paper Qualification。

## Live邊界

- 第一次Live與實際入金仍需人類批准。
- Live Context一旦由人類批准，若其中策略已具跨Session資格，Agent可自行決定每日是否留倉，不需逐筆請示。
- 提高絕對風險上限、新資產類別及重大異常後重啟仍需人類批准。

## 決策影響掃描

- 初次掃描：`workspace/decision-impact-scans/cross-session-agent-autonomy-20260727-initial.yaml`
- 固定點重掃：`workspace/decision-impact-scans/cross-session-agent-autonomy-20260727-final.yaml`
- 233項測試通過，Repository Audit 1,328項檢查、0個新失敗。
- 活動Mandate、夜盤Context、Protocol、策略狀態及五個Automation雜湊均未改變。
- 未處理項目：0。

