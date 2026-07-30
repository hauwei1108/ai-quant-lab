---
decision_id: sqlite-operational-runtime-rc4-canary-activation-20260730
created_at: 2026-07-30T23:24:30+08:00
owner: AI Hedge Fund Manager
status: approved
decision_type: paper_operational_release
impact_scan_status: completed
unresolved_items: 0
scope:
  path: workspace/governance/operating-scope/ai-quant-lab-tmf-paper-1.5.0.yaml
release_id: tmf-paper-rc-20260730-4
release_state: canary
live_effect: none
---

# SQLite 營運控制面 RC4 Canary 啟用

## 決定

在不變更資金、Risk、Broker 或 Live 權限的前提下，採用
`tmf-paper-rc-20260730-4` 作為唯一 Frozen RC，恢復未來交易日的 TMF
Experimental Paper 新風險入口，開始累積三個涵蓋日盤、夜盤與跨午夜的完整交易日 Canary。

## 已通過閘門

- 30 個專屬虛擬時間 Replay 全數通過。
- ops 與 report 離線 Preflight 均通過。
- 90 項 Frozen Binding 驗證無漂移。
- 326 項 Tool 測試全數通過。
- 正式 Audit 2,278 項檢查、0 項阻斷失敗。
- Windows Watchdog 已實機執行成功，且無 Agent、Risk、Broker、秘密或新增風險權限。

## 執行邊界

- 只恢復 `ai-quant-lab`、`ai-quant-lab-tmf-experimental-paper-4`、
  `ai-quant-lab-tmf-experimental-paper-5` 的未來排程。
- 不補跑 2026-07-30 已錯過的日盤或夜盤入口。
- 曝險監控仍依實際 submitted 委託或開放部位動態啟停。
- 任一 Frozen Binding、Contract、策略、Context、Policy、Tool 或 Automation
  Definition 改變，立即停止計數並建立新 RC。
- 三個完整交易日通過後只取得 `operational_ready`，不授予 Live。

## 執行證據

- Release Manifest：`workspace/releases/tmf-paper-rc-20260730-4.yaml`
- Offline Preflight：
  `workspace/release-preflight/results/operational-preflight-57a702602278ad0a2556.json`
- Watchdog：
  `workspace/automation/watchdog/windows-task-registration-2026-07-30-rc4.yaml`
- 影響掃描：
  `workspace/decision-impact-scans/sqlite-operational-runtime-release-freeze-20260730-rc4-pre-resume.yaml`
