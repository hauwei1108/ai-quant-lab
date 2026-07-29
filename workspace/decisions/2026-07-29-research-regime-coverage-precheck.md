---
decision_id: research-regime-coverage-precheck-20260729
created_at: 2026-07-29T21:11:16+08:00
analysis_as_of: 2026-07-29T21:11:16+08:00
owner: AI Hedge Fund Manager
status: approved
decision_type: platform_research_quality_gate
impact_scan_status: completed
unresolved_items: 0
---

# 自主研究 Regime 覆蓋率預檢

## 決定

依基金經理人於 2026-07-29 的「那就改善」授權，新增新自主研究的
**正式登錄前 Regime 覆蓋率預檢**。

新 Candidate 草稿必須先由確定性 `backtest coverage` CLI，以其預先固定的
Regime 規格、適用條件與固定 Config 計算歷史完整日盤的可分類／適用觀察數。
只有預檢達標並封存不可變 Evidence 的 Candidate，才可用 `strategy register`
成為正式 Candidate，並交給 `backtest run`。

預檢下限定為至少 12 個符合 Regime 的完整日盤觀察。這是防止「只有 1 個適用
觀察卻進入完整回測」的研究效率 Gate；它不是交易次數、不是績效判定，也不取代
既有的完整往返、成本、Walk Forward、Paper 或 Live Gate。

## 邊界

- 不修改既有不可變 Candidate、Backtest Run、Observation 或研究結論。
- 不改變市場、TMF／TX範圍、日夜盤、資金、Risk、Broker、Paper／Live、模型、
  排程時刻、通知或 Agent 權限。
- `coverage` 只計算歷史 Regime 覆蓋，不計算報酬、Sharpe、訊號、投資組合、
  風控或委託。
- 既有 Schema v4 Candidate 保持可讀；新自主研究 Candidate 升為 Schema v5，
  以雜湊綁定預檢 Evidence。

## 決策影響掃描

- 初次掃描：[2026-07-29-research-regime-coverage-precheck-initial.yaml](../decision-impact-scans/2026-07-29-research-regime-coverage-precheck-initial.yaml)。
- 已同步：Backtest／Strategy CLI 契約與測試、Research Agent／Skill／自主漏斗、
  Autonomous Research Context、Registry、離線 Release Preflight、Audit 與版本控制。
- 不需修改：活動 Paper Context、Architecture Scope、Risk、Broker、現行策略、
  實際 Automation 時刻與外部 Automation 設定。
- 第二次掃描：[2026-07-29-research-regime-coverage-precheck-final.yaml](../decision-impact-scans/2026-07-29-research-regime-coverage-precheck-final.yaml)已完成，`unresolved_items: 0`。

## 驗證結果

- Backtest／Strategy 專項回歸：108 項通過；全 Tool 回歸：290 項通過。
- 四個已登錄 Engine 的 Fingerprint 均保持原值；新增命令不屬於既有 Engine 行為面。
- `report audit --cycle 2026-07-29`保留一筆已存在的 AI Cost 硬閘門違規，沒有本決定造成的新阻擋；其歷史事實未被修改或隱藏。
- 離線 Release Preflight 只驗證發布可行性，不代表夜間排程已實際準時執行，也不改變任何投資資格。
