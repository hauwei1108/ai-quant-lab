---
decision_id: directional-carry-paper-readiness-20260724
created_at: 2026-07-24T18:54:00+08:00
owner: AI Hedge Fund Manager
status: approved
decision_type: strategy_lifecycle_and_readiness
strategy_id: tx-directional-carry
strategy_version: 0.1.0
---

# Directional Carry 下一階段決策

## 已知結果

`tx-directional-carry 0.1.0` 已通過事前 Validation，成為 `validated_candidate`：

- 完整期間 +105.25%、Sharpe 0.62、最大回撤 -17.77%。
- 四個 Walk Forward 窗口全部為正。
- 12 個事前參數變體全部為正。
- 4 點及 8 點成本壓力仍為正。
- 所有到期、持有契約、Regime 與缺價完整性閘門通過。

## 尚未完成

治理政策在 Paper 前仍要求：

- 使用帳戶權益與期貨保證金模型重算報酬與 Drawdown。
- 依本專案多次策略搜尋校正 Deflated 或 Probabilistic Sharpe。
- 評估加入 Strategy Portfolio 後的邊際 Sharpe、回撤與相關性。
- 設計凍結後的前瞻 Paper／Shadow 觀察及停止條件。

## 選項 A：批准 Paper Readiness Evaluation（建議）

授權 Agent 補齊上述模型、CLI、驗證與前瞻方案。策略先維持 `validated_candidate`，不送模擬或正式委託；全部通過後，再提交一次正式 `validated_candidate → paper` 決策。

## 選項 B：只做前瞻 Shadow

凍結策略，不新增帳戶／保證金、Deflated Sharpe 或 Portfolio 工具；只累積未見資料訊號與理論損益。短期不進入 Paper。

## 選項 C：暫停

保留 Validation 與 Candidate，但停止後續投入，Portfolio 繼續持有現金。

## 不包含的授權

任何選項都不批准正式交易、實盤權限、真實資金、風險限額變更或繞過 Risk／Broker Tool。

## 人類決策

使用者於 2026-07-24 選擇 `A`。

批准 Agent 建立帳戶權益／保證金、PSR／DSR、多重測試揭露、現金基準 Portfolio 邊際評估及前瞻觀察設計。策略在全部工作完成前維持 `validated_candidate`，不得建立 Paper、Simulation 或 Live 委託。

## 執行結果

- Readiness ID：`ready-dfe3cb4407ee8e6cdd27`
- 結果：`needs_prospective_evidence`
- 帳戶權益、保證金、最大回撤、PSR 與現金基準 Portfolio 閘門通過。
- DSR 0.8717 未達事前固定門檻 0.95；門檻未調降，策略維持 `validated_candidate`。
- 已建立自 2026-07-24 起、至少 252 個新完整交易日與 10 次完整往返的 Shadow Observation。
- 本結果沒有批准 Paper、Simulation、Live、資金或任何委託。
