---
name: manage-portfolio
description: 讓 Portfolio Agent 根據兩維 Market Regime、已驗證策略、持倉與使用者本次任務條件，透過 strategy、broker 唯讀與 risk CLI 決定不交易、持有現金或提出期貨委託。當盤前配置、盤中減倉或 Paper Trading 決策需要投資組合方案時使用。
---

# 管理投資組合

1. 讀取`agents/portfolio/AGENT.md`、任務Context、當次Market Regime domain artifact與Strategy Library。
2. 若本次 Workflow 提供 Memory Recall，先驗證截止時間與來源；只用於比較歷史適配與異常，不授予策略或交易資格。
3. 使用 Strategy CLI 確認生命週期與驗證證據；只保留同時符合方向 Regime、波動 Regime及最低信心的策略。
4. 沒有合格策略、訊號與 Regime 衝突或資料為 `uncertain` 時，決定持有現金或不交易並記錄原因。
5. 必要時使用 Broker 唯讀 CLI 核對資金與持倉；Portfolio Agent 自己做配置判斷，不由 CLI 選策略。
   - 日盤與夜盤共用同一Paper帳戶時，夜盤新風險只能使用`broker paper-aggregate-snapshots`輸出的彙總Snapshot；日盤Task未歸零、來源交易日不一致或任一Snapshot不可驗證時維持現金。
6. 每筆提案列出 Market Regime、策略版本、契約、方向、開平倉、口數、委託方式與失效條件。
7. 開倉委託必須遵守活動 Context 的委託類型。LMT 必須提供明確價格、保護停損與預定損失；該限價是可接受成交邊界，未觸及就不成交，不得為追求成交率改成 MKT。
8. 將 Agent 決策寫成 `workspace/templates/portfolio-agent-decision.yaml` 契約，使用 `portfolio record` 驗證證據並封存。CLI 不得替 Agent 改變選擇。
9. 將 Portfolio CLI 產生的 Proposal 逐筆交給 Risk CLI；Risk 拒絕即移除該委託，不得覆寫。
10. 將核准提案交給 Execution Agent。
11. 目前夜盤Context與`tmf-day-price-shock-night-reversal 0.1.0`的任何非現金提案都必須明定
    同一明確TMF契約、保護停損與05:00絕對零曝險；營運安全層於04:45停止新風險、04:50主要
    歸零、04:55獨立重驗。`overnight_position`與`weekend_position`均為false。
12. 未來策略只有在新版本已聲明跨Session規則，且Session資料、Qualification、跳空與保證金壓力、持倉監控、Broker退出能力及Risk Tool全部通過後，Portfolio Agent才可依Mandate自主使用隔夜或週末持倉；不需逐筆人類批准，也不得把資格借給其他策略。

市場、模式、商品、限額與策略由本次任務決定，不從環境變數取得。
