---
decision_schema_version: 1
decision_id: paper-aggregate-planned-loss-cap-20000-20261031
date: 2026-10-31
owner: Repository Owner
status: approved_for_implementation_disabled_until_release
decision_source: On 2026-10-31 11:22 Taipei the Owner replied "20000可以" in the research thread to the proposal in workspace/plans/2026-10-31-e1-turn-of-month-paper-path.md §6.2 (plan approved by merging PR #227 at 11:21); the values below take effect when the Owner merges this file and the E1 Paper Release carries them.
authority_effect: raises_paper_aggregate_planned_loss_cap_only
investment_decision: false
risk_approval: true
execution_authorization: false
live_effect: none
---

# Paper 帳戶總計畫損失上限 16,000 → 20,000（容納 multi-day lane 一口）

## Owner 決定（2026-10-31）

適用範圍：TMF Paper（模擬帳戶）Portfolio Runtime，日盤 lane 4 口加 multi-day lane 1 口。Live 不受本決定影響，仍為關閉。

| 項目 | 原值 | 新值 | 說明 |
| --- | --- | --- | --- |
| `maximum_total_planned_loss_twd`（帳戶總計畫損失） | 16,000 | **20,000** | = 5 口 × 4,000（4 個日盤策略各 1 口 ＋ multi-day lane 1 口）。名單增減時本值不自動跟著變，要另立 Decision |
| 總計畫損失對已驗證權益的比例 | 5%（÷20） | **6.25%（÷16）** | 模擬帳戶權益基準 320,000 × 6.25% = 20,000。見下方「為何改比例不改資金」 |
| `rules/tmf-multi-day-paper` `aggregate_risk.absolute_cap_twd` | 16,000 | 20,000 | 隨 E1 Release 出 1.2.0 版 |
| `rules/tmf-multi-day-paper` `aggregate_risk.equity_fraction` | 0.05 | 0.0625 | 同上 |
| `multidaypaper.PortfolioLimits.Validate` 的上限公式 | 日盤口數 × 4,000 | （日盤口數 ＋ 1）× 4,000 | 讓 multi-day lane 那一口算進可宣告的總計畫損失 |
| 每個策略 `maximum_planned_loss_twd` | 4,000 | 4,000 | 不變；E1 一口 380 點 × 10 + 加壓成本 160 = 3,960（准入時凍結） |
| `maximum_day_contracts` / `maximum_account_contracts` | 4 / 5 | 4 / 5 | 不變（2026-10-29 Decision） |

## 為何改比例不改模擬資金

研究串原提議「模擬資金 320,000 → 400,000」。查證後：模擬帳戶權益基準 320,000 同時是 Risk 快照有效性檢查（`AccountHighWaterTWD >= TMFCapitalTWD`）、Broker 閘道的權益合成與 Dashboard 損益曲線（權益 − 320,000）的基準；開跑中途改基準會讓 Risk 在新舊快照交接時拒絕，也會把 Dashboard 的累積損益平移 80,000。改比例只動一個除數，帳戶權益與損益曲線不受影響，效果同樣是 20,000。

## 不變的保護

- Risk 拒絕不可覆寫；Broker Tool 仍是唯一券商出口；日盤 13:43 歸零、13:44 獨立安全、對帳規則不變。
- 每個策略各自的停損距離與 4,000 元計畫損失不放寬。
- multi-day lane 仍最多 1 口、最長 20 個交易日、週末與換月規則事前宣告；日盤 lane 仍 4 口。
- 總計畫損失仍受「已驗證權益 × 6.25%」截斷：權益若跌到 256,000 以下，上限自動低於 16,000。
- 已知尾部風險（已揭露）：E1 歷史最差單筆為 2025-04-07 關稅跳空，TMF 一口 −1,713 點 = 17,130 元，超過單策略計畫損失；跨夜持倉的跳空無法用停損擋住。

## 生效方式

本檔合併後才算 Owner 核准。實際生效要等 E1 的 Paper Release：`rules/tmf-multi-day-paper-1.2.0.yaml`、`tools/ops/lib/daily_release.py` 的 `PORTFOLIO_LIMITS`／`PORTFOLIO_AUTHORITY`、`internal/multidaypaper` 的上限公式與比例、`rules/experimental-paper-fast-path.md` 的數字一併改版，Runtime 以本檔 SHA-256 綁定。Release 之前主機行為不變。

## 回退

另立 Decision 改回 16,000 與 5%，Release 一次。
