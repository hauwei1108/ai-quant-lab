# Tool Gap：多策略歷史重疊與帳戶合併風險

- 發現時間：2026-07-27T13:39:00+08:00
- 發現者：Portfolio Agent
- 狀態：待人類批准平台開發
- 影響：阻擋把第二個 Experimental Paper 策略加入活動多策略 Context；不阻擋策略本身取得 Experimental Paper 生命週期資格

## 缺少能力

目前：

- `backtest compare`只比較各 Run 的獨立績效。
- `backtest readiness`只支援既有 Portfolio 為現金的邊際評估，偵測到活動策略時會因缺少日期對齊報酬而停止。
- `portfolio align`只驗證單一決策日的多個 Signal 與 Agent 配置，不做歷史重建。

因此尚無 CLI 能以兩個不可變 Backtest Run 建立：

- 同日非零訊號與持倉重疊率。
- 同向、反向與單一策略有訊號的日數。
- 對齊每日淨損益與報酬相關。
- 一口總上限下的衝突處理情境。
- Carry 單獨、反轉單獨與合併配置的最大回撤、最差單日與風險增減。
- 缺日、契約不一致、樣本區間不一致與未對齊資料的 fail-closed 證據。

## 建議 CLI 契約

```text
backtest portfolio-compare \
  --runs <run_id,run_id,...> \
  --plan <multi_strategy_assessment.yaml>
```

輸出應是不可變 Artifact，至少包含：

- 所有輸入 Run、Plan、Market、Regime、Product Spec 與 Execution Profile 的 SHA-256。
- 明確的共同比較區間與缺日檢查。
- 每日策略 P&L、持倉方向、重疊／衝突分類與 Agent 事前宣告的衝突處理規則。
- 單策略與合併帳戶績效、回撤、最差單日、保證金與停損壓力摘要。
- Tool 只計算，不替 Portfolio Agent 選策略或配置資金。

## 安全邊界

- 未補齊此 CLI 前，不修改活動 Selector、Carry Paper Context、Automation 或當日配置。
- 不使用臨時腳本、Notebook、直接匯入模組或人工試算取代 Tool Gate。
- 不影響新策略已通過的獨立 Experimental Paper Qualification；但它維持未排程狀態。
- 實作屬平台開發，需使用者明確批准。

