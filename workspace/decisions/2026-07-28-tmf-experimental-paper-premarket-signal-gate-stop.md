---
decision_id: tmf-experimental-paper-premarket-signal-gate-stop-20260728
created_at: 2026-07-28T08:38:50+08:00
owner: Portfolio Agent／Governance Review Agent
status: approved
decision_type: routine_paper_failed_gate_stop
impact_scan_status: completed
unresolved_items: 0
---

# 2026-07-28 TMF雙策略Experimental Paper盤前停止新增風險決定

## 決定

本次維持20萬元Paper帳戶全現金，停止新增風險，不建立Alignment、Portfolio Risk Proposal、Risk Decision、Execution Authorization或Paper委託；本次兩個策略不得重跑或補做Signal。

## 證據

- Context 1.4.0、Protocol 2.0.0、活動Model Routing 1.3.0與AI Cost 1.1.0雜湊及Selector／Mirror均通過。
- 最新完整TMF日盤是2026-07-27；Market Agent判定`Bull × High`、信心0.95。
- Carry與Price Shock兩個策略均為`experimental_paper`且`portfolio_eligible=true`，但凍結Config的`end_date`均為2026-07-24。
- Strategy CLI已對兩策略各執行一次`--as-of 2026-07-27 --purpose paper`，均確定性回傳`signal_date_outside_config`，未建立Signal Artifact。
- Broker Paper Snapshot驗證權益200,000元、可用保證金200,000元、零口數、零部位及`production_accessed=false`。

## 風險與替代方案

- 缺少任一可驗證Signal是Context停止條件；不得修改Config、沿用歷史Signal、人工推導方向或依盈虧選擇策略。
- 沒有Signal時無法合法執行`portfolio align --purpose paper_planning`；未建立Alignment是停止結果，不是可補造的缺件。
- 曝險監控持久化狀態已是`PAUSED`且不需變更。Codex Automation管理Tool本次無Handler，已另建非阻擋Tool Gap；不得直接編輯Automation檔。

## 通知與後續

- Report CLI已建立去識別異常Outbox；Gmail Connector已寄給已驗證帳號本人，Report CLI已保存雜湊化送達回執。
- Governance Review須建立可前瞻評估的版本化Config或Signal Runtime契約，完成新版本、雜湊、測試、Audit與決策影響固定點後，下一個完整交易日才可重新執行。
- 不補做或改寫2026-07-28本次盤前決定。

## 不變的安全邊界

- Risk Tool拒絕不可覆寫；本次沒有Risk Proposal，也不代表Risk核准。
- 未登入正式帳務、未啟用CA、未使用Simulation、未送正式委託、未建立Live Authorization或使用真實資金。
- 全帳戶最多一口、正常預定損失3,000元及絕對上限4,000元維持不變。

## 決策影響掃描

- 初次掃描：`workspace/decision-impact-scans/tmf-premarket-signal-gate-stop-20260728-initial.yaml`。
- 固定點重掃：`workspace/decision-impact-scans/tmf-premarket-signal-gate-stop-20260728-final-rescan.yaml`，SHA-256 `a7c37d4ffb2ab58b41b1b1e056b29d12a9b51bf1c63f54a8b97bdd34d5a0b0df`。
- 更新需求：無。
- 未處理項目：0。
