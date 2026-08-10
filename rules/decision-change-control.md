# 重大決策變更控制

## 何時需要

只有下列變更需要建立版本化 Decision 與有界影響檢查：

- 市場、商品、券商或資產類別範圍。
- 資金、Risk 硬上限、保證金或持倉權限。
- Paper／Live 權限、第一次入金或重大異常後恢復。
- 外部 Tool／CLI 契約、交易 Runtime、正式部署或 Automation 排程。
- 會改變多個 Module caller 的共享 Seam、資料 Migration 或不可逆架構方向。

Market Regime、Idea 淘汰、Backtest 結果、Validation、cash、Portfolio 提案、Risk 拒絕、Execution 結果與 Review 是例行 domain decision。它們由各自 Tool／Artifact記錄，不建立全域影響掃描。

## 最小影響檢查

重大 Decision 只檢查實際可能受影響的項目：

1. 權限、資金與 Live 邊界。
2. Risk、Broker、Execution 與 Reconciliation。
3. 直接相關 Context、Policy、Strategy、CLI Contract 與 Runtime caller。
4. 正式部署、Automation、回滾與必要測試。
5. Secret、通知與資料安全。

不要求對無直接依賴的 Rules、Agents、Skills、歷史 Evidence 或所有 Session 做零影響掃描，也不要求為零更新結果建立第二份固定點 Artifact。

## 人類決定

需要人類明確決定的項目，必須記錄選項、代價、選定範圍及來源。已批准範圍內可回復的 Module 內部實作、測試結構與局部資料格式，由 Agent 自主決定。

## 生效與安全

- 增加權限或風險前，所有直接受影響的安全控制與測試必須完成。
- 未完成項目只阻止受影響的風險或發布，不阻止無關研究與局部開發。
- 停損、取消、降低部位、強制歸零與 Kill Switch 可立即執行。
- 不覆寫歷史 Decision 或交易 Evidence；變更重大決定時建立新版本並保留來源關係。
