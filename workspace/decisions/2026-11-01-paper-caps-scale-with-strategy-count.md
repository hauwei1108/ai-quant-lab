---
decision_schema_version: 1
decision_id: paper-caps-scale-with-strategy-count-20261101
date: 2026-11-01
owner: Repository Owner
status: approved_for_implementation_disabled_until_release
decision_source: On 2026-11-01 21:35 Taipei the Owner wrote「能進paper的策略 都進 不用備選了」in the research thread; at 21:41 the Owner chose「上限跟著策略數放大」on the decision card about how to fit T1, B1, N1 and S1 next to the current Paper strategies, and confirmed「跟著策略放大」in a message. Plan workspace/plans/2026-11-01-paper-add-t1-b1-n1-s1.md. Each value below takes effect only when the Owner merges the Release PR that carries it.
authority_effect: raises_paper_contract_and_aggregate_planned_loss_caps_with_admitted_strategy_count
investment_decision: false
risk_approval: true
execution_authorization: false
live_effect: none
---

# Paper 上限跟著策略數放大

## Owner 決定（2026-11-01）

能過研究門檻的策略都進 Paper（T1、B1、N1、S1，各 1 口），帳戶上限跟著策略數一起放大，不再列備選。適用範圍：TMF Paper（模擬帳戶）Portfolio Runtime。Live 不受本決定影響，仍為關閉。

規則：每多一個准入的策略，帳戶就多 1 口、總計畫損失多 4,000。每個策略各自的上限不變：最多 1 口、計畫損失最多 4,000。新值寫在帶進該策略的 Release PR，Owner 合併那個 PR 才生效。最終上限如下表。

| 項目 | 2026-10-31 值 | 本決定最終上限 | 說明 |
| --- | --- | --- | --- |
| 日盤 lane 口數（`maximum_day_contracts`，含夜盤策略） | 4 | **6** | 加 S1（日盤）與 N1（夜盤）各 1 口 |
| multi-day lane 口數（`maximum_multi_day_contracts`） | 1 | **3** | E1、T1、B1 各 1 口；同一策略最多 1 口 |
| 帳戶口數（`maximum_account_contracts`） | 5 | **9** | = 日盤 lane ＋ multi-day lane |
| 帳戶總計畫損失（`maximum_total_planned_loss_twd`） | 20,000 | **36,000** | = 9 口 × 4,000 |
| 總計畫損失對已驗證權益的比例 | 6.25% | **11.25%** | 模擬帳戶權益基準 320,000 × 11.25% = 36,000。權益下跌時上限自動跟著縮小 |
| multi-day lane 每口跨夜壓力宣告上限 | 20,000 | 20,000 | 不變；3 口合計最多 60,000 |
| 每個策略的計畫損失 | 4,000 | 4,000 | 不變 |

更正：決策卡上寫的帳戶 10 口有誤，正確是 9 口（日盤 6 ＋ multi-day 3）。

## 分批生效

| Release | 加入的策略 | 日盤 | multi-day | 帳戶 | 總計畫損失 |
| --- | --- | --- | --- | --- | --- |
| 目前（2026-10-31） | E1 | 4 | 1 | 5 | 20,000 |
| 第一批 | T1 | 4 | 2 | 6 | 24,000 |
| 之後 | B1、N1、S1 | 各加 1 | B1 加 1 | 跟著加 | 每口加 4,000，最多 36,000 |

權益比例 11.25% 從第一批起生效。總計畫損失取「已驗證權益 × 11.25%」和「當批上限」兩者中較小的值。

## 不變的保護

- Risk 拒絕不可覆寫；Broker Tool 仍是唯一券商出口；日盤 13:43 歸零、13:44 獨立安全、對帳規則不變。
- 每個策略各自的停損距離與 4,000 元計畫損失不放寬；每張委託 1 口。
- multi-day lane 每個策略最多 1 口、最長 20 個交易日，不換月；週末與跨夜壓力事前宣告。
- 模擬資金基準 320,000 不改（理由見 `workspace/decisions/2026-10-31-paper-aggregate-planned-loss-cap-20000.md`）。
- 本決定不授予 Live、不提高實際入金，也不改 Live 准入門檻。
