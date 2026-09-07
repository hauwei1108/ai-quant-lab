# Strategy Library

以 `strategy list` 與 `strategy show --id <id> --version <version>` 查詢目前登錄內容。`stage` 是原有生命週期；`research_disposition` 另外顯示仍生效的研究處置及結論引用，避免將已淘汰的 idea 或 backtested 版本當成活動候選。來源雜湊無法驗證時，研究處置回報 unknown。

研究處置包括 retired、needs_evidence、watch、reference_only 與 promising_unqualified，不授予或撤銷交易權限。Paper 資格、實際試跑、成交與完整對帳是不同狀態；不能從 Library 或 stage 推定已完成 Paper。

Go Strategy Engine 原始碼與中性測試 fixture 只是平台計算能力，不代表任何策略已 Qualification、可進 Paper 或可交易。

新策略必須重新建立並驗證：

- 可否證假設
- 適用與不適用市場
- 完整交易規則
- 參數邊界
- 資料與成本假設
- 風險及失效條件
- 版本與證據索引

依凍結假說與 Coverage 契約登錄 idea，再執行回測與相應資格程序。既有 Qualification、實際營運狀態與 Live 人類批准仍各自由正式來源驗證；歷史版本只供研究與重現。
