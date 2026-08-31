# Tool Gap — Coverage-insufficient exploratory performance

## 現況

新版研究方法允許資料完整、規則已凍結但正式 Coverage 不足的假說，在已公開的
Discovery／Pre-holdout 區間執行一次無資格效果的探索損益。現行 Backtest CLI 多數近期 Engine
只有 `coverage`，沒有確定性 `run --hypothesis-file` 績效能力。

Bear opening VWAP 已用既有績效 Engine 完成第一個有界實作；其餘項目不得用 Notebook、臨時
腳本或直接讀資料庫取代正式 CLI。

## 最小能力

依 `conclusion.yaml` 的 `next_screen_priority` 逐一增加 Engine-specific historical run：

- 精確綁定原 Candidate／Hypothesis、Coverage Artifact、Config、資料與 Engine SHA。
- 只讀原本已公開區間，強制 final holdout sealed。
- 只執行原凍結方向、門檻、成本、Regime、進場與退出；禁止參數搜尋。
- 輸出完整往返、毛利、成本後損益、勝率、最佳交易集中度、移除最佳交易後損益、窗口與 Regime。
- Artifact 固定標記 `exploratory_performance_screen_only`、`lifecycle_effect: none`。
- 不加入 Strategy registration、Signal、Validation、Paper、Risk、Broker、Automation、Deployment 或 Live。

## 優先順序

1. TXO OI center migration：97／100，兩段近期窗口都已達40。
2. Bear Friday de-risking：總數112，但第二段近期只有9。
3. Bull opening countermove failure：總數48，但第一段近期只有5。
4. Government-bank support：61／60，但第一段近期13／20。
5. TWSE sector relative strength AI-era：61／60，多空達標但第一段27／30。
6. Bull opening VWAP excessive-gap veto：保留171筆，但衝突15／20；需比較 veto 與 retained 的原始交易結果。

完成一條只解除該 Engine 的探索損益能力，不授予其他 Engine 或任何交易權限。
