# FinMind 大戶持股比例研究能力

狀態：`resolved_offline_milestone_verified_research_only`（2026-08-24）

## Gap

現行 `market data sync`／`market health` 沒有登錄 FinMind `TaiwanStockHoldingSharesPer`，因此 Research Agent 無法透過受治理的唯讀 CLI 驗證「大戶撤退擴散」假設。直接呼叫 FinMind API、SDK 或本機資料庫會繞過不可變 Snapshot、資料完整性與秘密邊界，禁止使用。

## 已批准的最小解法

- 公開 seam：現有 `market data sync` 與 `market health`。
- Provider：FinMind Sponsor `TaiwanStockHoldingSharesPer`。
- Universe：代碼符合 `^[1-9][0-9]{3}$` 的台灣四碼混合市場證券。
- 大戶：Provider 可明確辨識的 `400001` 股以上持股級距。
- 輸出：每個日期、每個證券一筆大戶持股比例，不在 Market Tool 內加入投資判斷。
- 時間安全：資料日期後至少隔兩個日曆日，才可由下一個完整 TX 交易觀察使用；實際更新時間仍為 `UNKNOWN`。
- 失敗關閉：日期、欄位、級距、重複列、比例、總計或 Universe Coverage 不完整時不建立 Snapshot。
- 真實 probe 已觀察最高級距標籤為 `more than 1,000,001`；只加入這個實證格式，其他未知格式仍拒絕。
- 真實 probe 已觀察非級距列 `差異數調整（說明4）`；依 TDCC 級距定義排除，不計入大戶、小戶或級距比例。
- 權限：Research only；無 Order、Paper、Risk、Broker、Automation、Deployment 或 Live 效果。

## 完成條件

1. 公開 CLI 的 red → green 契約測試通過。
2. Source adapter 的真實欄位與錯誤語意測試通過。
3. 以 CLI 執行小型真實唯讀 probe，確認 Sponsor entitlement、級距標籤、日期與 Coverage；不輸出 Token 或帳號。
4. CLI Contract、Registry、格式、秘密掃描與相關 Market 測試通過。

只有上述條件成立，Research Agent 才能固定「大戶撤退擴散」的訊號門檻與樣本切分；此 Tool Gap 的完成不代表策略有 Edge，也不授予 Paper 或 Live。

## 驗證結果

- `market entitlement`：Sponsor、每小時 6,000 次；不輸出帳號或 Token。
- `market data sync`：2024-01-05 與 2024-01-12 各 2,741 檔合格四碼證券；2024-01-04 正確回覆無週資料。
- 真實級距與調整列已依上方契約 fail-closed 正規化；兩個成功 Snapshot 均為 immutable 並具有 SHA-256。
- `market health` 已登錄 `TAIWAN-FOUR-DIGIT-LARGE-HOLDER-SHARE`。
- Market Source／CLI 相關測試 109/109 通過，Python 編譯、YAML 解析與 `git diff --check` 通過。
