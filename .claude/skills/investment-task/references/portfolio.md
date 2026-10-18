# Portfolio 與 Risk

Paper 的每日策略選擇由已批准的 Runtime Program 執行（`docs/operations/aws-cloud-runtime.md`）。這裡適用於互動式或 Research Context 中以 CLI 進行的 Portfolio 判斷；結論要進入 Paper，必須經 `paper-ops` 與新的 Release。

## 輸入

- 本次 Context 與活動 Mandate。
- 當次的 Market Regime artifact（[market.md](market.md)）。
- 策略生命週期與驗證證據（`strategy` CLI、`rules/strategy-lifecycle.md`）。
- Broker 唯讀的帳戶與部位快照；日夜盤共用 Paper 帳戶時，用涵蓋所有 Context 的彙總 Snapshot。
- 選用：決策前的 Memory Recall，只用於比較歷史適配與異常，不授予策略或交易資格。

## 決策步驟

1. 用 `strategy` CLI 確認生命週期與驗證證據，只保留同時符合方向 Regime、波動 Regime 與該策略最低信心的策略。不得使用未驗證、Regime 不相符或處於禁止 Regime 的策略。
2. Signal 由 `strategy evaluate` 產生。Research Signal 可用研究合格的策略；Paper Signal 另需 `experimental_paper` 以上且 `portfolio_eligible=true`。沒有確定性 Runtime 的策略只記錄 Tool Gap，不臨時重寫。
3. 沒有合格策略、訊號與 Regime 或方向衝突、資料為 `uncertain`，或 Regime 信心低於策略門檻時：持有現金或不交易，並記錄原因與重新評估條件。
4. Paper 只能選生命週期與 Context 都允許進入 Paper、Qualification 可驗證且與當前兩維 Regime 相符的策略（以 `rules/strategy-lifecycle.md`、`strategy` CLI 與 Context 的 `strategy_eligibility` 為準）。Live 只能選 `live_eligible` 或 `live`，且必須有本次 Live Context 與 Owner 批准。
5. 每筆提案列出 Market Regime、正式 Strategy ID 與版本、明確契約、方向、開平倉、口數、委託方式、失效條件與理由。Strategy ID 必須與 Risk Proposal 完全相同，不用暱稱、舊名，也不改寫版本格式。
6. 開倉委託類型必須符合活動 Context。LMT 要用最新的完整資料給出明確價格、保護停損與預定損失；該價格是可接受的成交邊界，未觸及就不成交，不得為了成交率改成 MKT。
7. 決策檔依 `tools/portfolio/CLI.md` 的 `record` 契約撰寫，可先加 `--dry-run`，再以 `portfolio record` 驗證證據並封存。CLI 只驗證與封存，不替 Agent 選策略或改變選擇。
8. 多策略時用 `portfolio align`：同一商品出現相反的非 flat 訊號時，只能全部持有現金或只選其中一個；總預定風險與總口數不得超過 Context 上限；`research_rehearsal` 不產生交易。
9. Context 允許建立 Proposal 時，每筆交給 `risk evaluate`；Risk 拒絕就移除該委託，不得覆寫。互動式 session 到此為止。

## 共用帳戶與跨 Session

- 日夜盤共用同一 Paper 帳戶時，夜盤新風險只能使用 `broker paper-aggregate-snapshots` 產生的彙總 Snapshot；Risk 使用的 Snapshot 必須合併日夜盤的當日損益、口數與高水位。日盤 Context 未歸零、來源交易日不一致或任一 Snapshot 無法驗證時，持有現金。
- 跨 Session 自主權不是通用豁免。只有策略新版本已聲明跨 Session 規則，且 Session 資料、Qualification、跳空與保證金壓力、持倉監控、Broker 退出能力與 Risk Tool 全部通過，Portfolio 才可在活動 Mandate 的絕對風險上限內，自主使用隔夜或週末持倉。這不需要逐筆請示 Owner，但資格不得借給其他策略。
- 其他策略維持原有的歸零邊界，例如策略版本或 Context 要求夜盤 05:00 前歸零；Mandate 的一般自主權不得放寬它。跨越曆日午夜本身不等於跨 Session 持倉。從 Session 內歸零改為跨 Session 持有，必須建立新策略版本（`rules/strategy-lifecycle.md`）。

## Research 模式演練

- 只在明確建立且通過驗證的 Research Context 下執行；沒有時不執行，也不得從 Git 歷史挑選舊 Context。
- 不送單，不呼叫 Risk 或 Broker；Context 禁止 orders 時只能做 cash 決策。
- 流程：資料狀態 → 證據（`market summary`、`market indicators`）→ 兩維 Regime → `strategy evaluate` → cash 決策 → `portfolio record`。任一步失敗、證據雜湊不符、資料尚未完整或遇休市時，停在 `waiting_no_complete_market_session`、`stopped_data_integrity` 或 `stopped_tool_gap`，不繼續下游。
- Research Context 不得自行切換成 Paper，非 flat 的 Signal 也不會自動升級策略。要進入 Paper，必須另建 Paper Context 並經 `paper-ops`。
