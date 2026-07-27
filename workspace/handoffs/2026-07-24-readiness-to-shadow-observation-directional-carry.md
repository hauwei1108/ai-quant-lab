---
handoff_id: readiness-to-shadow-tx-directional-carry-0.1.0
task_id: directional-carry-shadow-observation-2026-07-24
cycle_date: 2026-07-24
created_at: 2026-07-24T19:18:00+08:00
from_agent: Validation Agent
to_agent: Backtest Agent
status: waiting_for_new_data
requires_human_approval: false
---

# 交接主旨

將 `tx-directional-carry 0.1.0` 以完全凍結版本交付前瞻 Shadow Observation。

## 使用的資料與 Tool

- 來源 Validation：`val-5fbf79ccf40bae0a490d`，Decision 為 `validated_candidate`
- 來源 Readiness：`ready-dfe3cb4407ee8e6cdd27`，Decision 為 `needs_prospective_evidence`
- 未通過閘門：DSR 0.8717，事前門檻 0.95
- Strategy SHA-256：`9fadb9993057dba80e6e1f714b890e25db583ac769080cd4cf994685992d2760`
- Market CLI Run ID：`0bf877a2b10a4dbe8a6734c4eceda512`
- 資料截止日：2026-07-24
- 固定 Config：`workspace/observations/configs/tx-directional-carry-0.1.0-forward.yaml`

## 結論與證據

Observation 自 2026-07-24 開始。目前資料只到起始日，沒有可完成的下一期報酬，依 Workflow 不執行空 Backtest。

## 風險與假設

- 歷史研究情境最大帳戶回撤為 -33.12%，接近事前 -35% 限制。
- 歷史最差單日損益為 -368,200 元；100 萬元僅是研究情境，不是批准資金。
- 歷史報酬偏態 2.76、Pearson 峰態 64.69，分布高度非正態。
- 本觀察不會改寫既有 Validation 或 Readiness，也不會觸發 Risk、Broker 或委託。

## 未完成事項

- 累積至少 252 個起始日後的完整交易日。
- 累積至少 10 次完整往返交易。
- 全期間維持策略 SHA 一致，且禁止與 uncertain Regime 曝險為零。

## 接收者下一步

每個交易日盤後先以 Market CLI 檢查新資料；有新完整期間才用固定 Config 呼叫 Backtest CLI。達門檻後只提出「是否建立新 Validation Cycle」的決策，不得自動升級至 Paper。
