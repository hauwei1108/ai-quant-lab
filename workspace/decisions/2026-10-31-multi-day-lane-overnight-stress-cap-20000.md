---
decision_schema_version: 1
decision_id: multi-day-lane-overnight-stress-cap-20000-20261031
date: 2026-10-31
owner: Repository Owner
status: approved_for_implementation_disabled_until_release
decision_source: On 2026-10-31 13:35 Taipei the Owner chose option A「多日 lane 上限改 20,000」on the decision card「E1 跨夜壓力 17,130 超過 Risk 的 15,000 上限，怎麼處理？」in the research thread; takes effect with the E1 Paper Release that carries it.
authority_effect: raises_multi_day_lane_overnight_stress_declaration_cap_only
investment_decision: false
risk_approval: true
execution_authorization: false
live_effect: none
---

# multi-day lane 跨夜壓力宣告上限 15,000 → 20,000

## 背景

Risk 規則 `buffered_overnight_worst_loss_must_fit_daily_forced_pause`（`rules/risk-policy-1.3.0.yaml`）要求跨夜部位宣告的「加壓後最差跨夜損失」不得超過每日強制暫停門檻 15,000。E1（`tmf-turn-of-month-long@0.1.0`）在准入時照實宣告歷史最差跨夜跳空 17,130（2025-04-07），Risk 會以 `invalid_overnight_stress` 拒絕其進場。

## Owner 決定（2026-10-31）

| 項目 | 原值 | 新值 | 說明 |
| --- | --- | --- | --- |
| multi-day lane 跨夜壓力宣告上限（`paperrisk.TMFMultiDayOvernightStressCapTWD`、Context `overnight_stress_twd` 上限） | 15,000（等於每日強制暫停） | **20,000** | 等於帳戶總計畫損失上限（`2026-10-31-paper-aggregate-planned-loss-cap-20000.md`）；只適用 lane = `multi_day` 的部位 |
| 日盤 lane 夜盤部位的跨夜壓力上限 | 15,000 | 15,000 | 不變，仍綁每日強制暫停 |
| 每日強制暫停門檻（`TMFDailyForcedPauseTWD`） | 15,000 | 15,000 | 不變；E1 真的跳空到 17,130 時，帳戶當日虧損達 15,000 仍照常暫停新風險 |
| 每策略計畫損失、停損距離 | 不變 | 不變 | E1 仍為 380 點 × 10 + 160 = 3,960 |

## 不變的保護

- Risk 拒絕不可覆寫；多日 lane 只有一口、最長 20 個交易日。
- 宣告值只決定「能不能進場」，不放寬任何停損、每日虧損或回撤門檻。
- 已揭露尾部風險：跨夜跳空無法用停損擋住，E1 一口最差可虧約 17,130。

## 生效方式

隨 E1 Paper Release 生效：`internal/paperrisk`、`internal/agentpaperexecution` 的上限、`rules/tmf-multi-day-paper-1.2.0.yaml` `holding.multi_day_overnight_stress_cap_twd`。Release 之前主機行為不變。

本檔以 SHA 綁進 Release：`rules/tmf-multi-day-paper-1.2.0.yaml` 的 `overnight_stress_decision`、`tools/ops/lib/daily_release.py` BINDINGS 的 `overnight_stress_decision`（Release manifest 與 `validate_release_semantic_cross_bindings` 會驗）、多日策略 Context 的 `repository_evidence`。改動或回退本檔都會讓既有 Release 驗證失敗，只能隨新 Release 生效。

`rules/risk-policy-1.3.0.yaml` 的 `buffered_overnight_worst_loss_must_fit_daily_forced_pause` 不改：它仍是日盤 lane（含夜盤部位）的規則；多日 lane 的例外只記在 `tmf-multi-day-paper-1.2.0.yaml`，程式以 lane 分流。

## 回退

另立 Decision 改回 15,000，Release 一次。
