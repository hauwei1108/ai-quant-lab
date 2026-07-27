# 權限規則

## Agent 可自主執行

- 取得及驗證資料
- 研究、回測與驗證
- 判斷 Market Regime
- 產生投資組合與 Paper Trading 提案
- 呼叫固定 Risk Tool
- 在Mandate 2.0與全部Tool Gate通過後，自主啟用、暫停、替換及淘汰Experimental Paper策略
- 執行已通過Risk Tool且只作用於本地Paper帳戶的委託
- 將Report CLI已驗證的去識別異常Outbox，透過已批准Gmail Connector寄給`fund_manager`別名，並以Report CLI保存送達回執
- 產生交接與報告

## 需要人類明確指示

- 本次任務的市場、模式、商品、策略與限額
- 開啟實盤
- 提高風險或投入資金
- 第一次Live、實際入金、提高絕對風險上限、新資產類別及重大異常後重啟
- 新券商或新資產類別

## 永不可由 Agent 覆寫

- Risk Tool 拒絕
- Broker Tool 唯一交易出口
- 稽核紀錄
- 未經Report CLI驗證的外部通知及既有送達回執
- 未驗證策略不得進入實盤
