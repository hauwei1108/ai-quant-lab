# 重大架構範圍確認 Workflow

## 觸發條件

新增或改變市場、商品、券商、資金／Risk硬上限、Paper／Live權限、外部CLI Contract、交易Runtime、正式部署、資料庫或不可逆Migration時執行。已批准Scope內可回復的Module內部實作不觸發。

## 步驟

1. 說明已證實Fact、需要維持的外部Contract與真正需要人類決定的項目。
2. 對每個待決項目提供候選方案、建議、代價、可逆性與Rollback。
3. 人類決定後，記錄精確範圍、明確不包含項目與決策來源。
4. 只檢查直接受影響的Context、Policy、Risk、Broker、Runtime、部署與測試。
5. 未決事項只阻止受影響的方向或權限，不阻止無關研究與Development。

策略Session依實際Signal、Execution、Holding與Exit Exposure處理；平台Session能力在Operational Release另行驗證。

停止新風險、取消、停損、降低部位、強制歸零或Kill Switch不等待Scope確認。
