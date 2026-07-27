# Tool Gap Resolution：多策略歷史重疊與帳戶合併風險

- 建立時間：2026-07-27T13:54:00+08:00
- 對應 Tool Gap：`workspace/tool-gaps/2026-07-27-multi-strategy-historical-overlap-cli.md`
- 狀態：已解決，待最終 Audit 固定
- Backtest Engine：1.18.0

## 已完成能力

新增：

```text
backtest portfolio-compare --runs <run_id,run_id,...> --plan <multi_strategy_assessment.yaml>
```

能力包括：

- Run、Strategy State、Plan與Execution Profile SHA-256綁定。
- 共同商品、Market、Regime與Product Spec證據對齊。
- 明確共同日期集合；缺日、重複日期及起訖不符 fail-closed。
- 單日重疊、同向、反向、各策略獨有活動與每日P&L相關性。
- `cash_on_overlap`、`agreement_then_cash`及事前固定`priority`情境。
- 禁止事後最佳P&L選擇。
- 一口總上限、帳戶權益、Sharpe、回撤、最差單日與保證金使用率。
- 不可變 Portfolio Comparison Artifact。

## Golden Tests

- 反向訊號即使其中一個事後獲利仍依規則持有現金。
- 同向重疊只保留一口。
- 缺少共同執行日 fail-closed。
- 重疊時明確契約不一致 fail-closed。
- `best_pnl`事後政策被拒絕。
- 相同證據重跑只回放同一不可變Artifact。

## 實際驗證

- Plan：`workspace/validation/plans/tmf-carry-price-shock-portfolio-comparison-1.0.0.yaml`
- Artifact：`workspace/validation/portfolio-comparisons/portfolio-comparison-b9db1c70e9986f992a17.json`
- Decision：`qualified_for_portfolio_agent_review`
- Tool本身未做Portfolio決策、未建立Risk Approval、Execution Authorization或Broker Event。

