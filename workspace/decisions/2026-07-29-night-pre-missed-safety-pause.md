---
decision_id: night-pre-missed-safety-pause-20260729
created_at: 2026-07-29T14:25:11+08:00
owner: AI Hedge Fund Manager
status: approved_pending_propagation
decision_type: emergency_risk_reduction
impact_scan_status: in_progress
unresolved_items: 1
---

# 夜盤盤前未留下啟動證據：暫停 15:00 進場閘門

## 決定

在夜盤盤前 `14:15` 的 10 分鐘啟動期限結束時，工作區沒有可驗證的 Run、Handoff、
Automation Run Ledger 或 Readiness Artifact。因此立即將既有的
`ai-quant-lab-tmf-experimental-paper-5`（15:00 夜盤進場狀態閘門）切換為 `PAUSED`。

此為降低風險的暫時動作：不補跑已錯過的盤前、不建立 Paper 委託、不改變 04:55 強制歸零
或 05:10 收盤檢討。恢復前只可恢復未來排程，且必須先完成遺漏盤前的營運驗證與治理審查。

## 時間序列與證據

- `analysis_as_of`：`2026-07-29T14:25:11+08:00`。
- 預定時間：`2026-07-29T14:15:00+08:00`；契約允許啟動期限為 600 秒，截止
  `2026-07-29T14:25:00+08:00`。
- 14:25:11 檢查時，`workspace/automation/run-ledger/`、`readiness/`與`canary/`均沒有
  本次夜盤的 Artifact；`workspace/runs/`與`workspace/handoffs/`在 14:10 後亦無夜盤盤前成果。
- 同日 13:48 日盤狀態閘門的 Run 已顯示只依既有 Workflow 執行，未留下新的 Automation
  Ledger；這是「僅以 Workflow 文字傳遞驗證步驟不足」的直接證據，但不是夜盤排程未觸發的根因。
- 外部 Codex Automation 的實際啟動紀錄無可驗證來源，因此夜盤盤前未啟動的根因為 `unknown`。

## 安全邊界

- 不變更排程時間、頻率、模型、推理強度、執行環境或通知政策。
- 不改變 Context、Risk 限額、Broker、Paper 或 Live 權限；Live 仍關閉。
- 保留 `ai-quant-lab-tmf-experimental-paper-6`（04:55 強制歸零）與
  `ai-quant-lab-tmf-experimental-paper-7`（05:10 收盤檢討）為 ACTIVE。

## 防止再次遺漏的同步

日盤與夜盤共九個既有關鍵 Automation Prompt 均已加入不可省略的明確要求：
先建立 `report automation-run --phase start` Ledger，必要時先執行
`report automation-gate --new-risk`，原 Workflow 的 Run 封存後再建立
`--phase terminal` Ledger。缺 Ledger、Gate 失敗或逾時時，必須封存
`fail-closed`／cash，不能只宣稱已讀取 Workflow，也不能補造歷史週期。

這是既有驗證契約的 Prompt 傳遞修正，不改排程、模型、環境、通知或任何交易權限。
依契約，Prompt 綁定變更會使營運 Canary 重新從零累積；它不影響策略資格、Paper
權限或 Live 閘門。

## 尚未能驗證的控制面

直接設定檔已通過TOML、雜湊與非授權欄位驗證，且Registry已同步；但Codex Automation
管理Handler仍不可用，無法取得外部排程器是否已重新載入15:00 PAUSED設定，或14:15實際
啟動歷程。此項只能標示為 unknown，不得據此恢復新風險。它由既有
codex-automation-update-handler-unavailable-20260728 Tool Gap追蹤。

## 決策影響掃描

- 掃描紀錄：`workspace/decisions/2026-07-29-night-pre-missed-safety-pause-impact-scan.yaml`
- 在固定點重掃與版本同步前，不得視為完整生效。
