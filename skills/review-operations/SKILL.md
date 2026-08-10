---
name: review-operations
description: 讓 Review Agent 盤後核對市場判斷、策略、Portfolio、Risk、委託、成交、持倉與交接品質，產生日報及待批准改善事項。當使用者要求盤後檢討、Agent 績效、異常調查或每日報告時使用。
---

# 檢討投資作業

1. 讀取`agents/review/AGENT.md`、當日domain artifacts、重大Handoff、Decision與CLI稽核輸出。
2. 使用 Report 與 Broker CLI 核對決策、成交、部位與損益。
3. 分開評估投資結果、策略品質、執行品質與流程遵循。
4. 不以單日盈虧判定 Agent 或策略有效。
5. 將 Tool Gap、資料問題與違規分開列示。
6. 產生日報；需要改政策、升級策略或調資金時建立待批准 Decision。
7. 對帳與當次交易證據驗證完成後，將已核對週期事實交給Memory Agent；單日盈虧只能是Observation，不得直接成為Rule。

證據不足時標記未知，不得補寫推測。
