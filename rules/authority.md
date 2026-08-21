# 權限規則

## Agent 可自主執行

- 取得及驗證資料
- 研究、回測與驗證
- 判斷 Market Regime
- 產生投資組合與 Paper Trading 提案
- 呼叫固定 Risk Tool
- 在Mandate 2.0與全部Tool Gate通過後，自主啟用、暫停、替換及淘汰Experimental Paper策略
- 在活動Mandate的絕對風險上限內，對已由版本化策略、Context、Qualification、Risk與Broker Tool明確支援的策略，自主決定隔夜、跨日夜盤及週末持倉；不需要逐筆或逐策略向人類批准
- 執行已通過Risk Tool且只作用於本地Paper帳戶的委託
- 由獨立Operational QA Agent制定測試計畫、拒絕證據不足的Release，並對已完成的正式Runtime、故障告警及E2E證據作出放行判定
- 將 Report CLI 已驗證的去識別異常寫入 Runtime SQLite，並由 AWS CloudWatch／SNS 正式告警；正式投遞不得依賴本機 Credential Store、Agent 或 Connector
- 產生交接與報告

## 需要人類明確指示

- 本次任務的市場、模式、商品、策略與限額
- 開啟實盤
- 提高風險或投入資金
- 第一次Live、實際入金、提高絕對風險上限、新資產類別及重大異常後重啟
- 新券商或新資產類別

跨Session自主權不等於通用豁免。策略沒有明確的跨Session規則、資料、成本、跳空與保證金壓力、持倉期間監控、退出方式及Broker能力時，Agent必須維持該策略原有歸零邊界。

## 永不可由 Agent 覆寫

- Risk Tool 拒絕
- Broker Tool 唯一交易出口
- 稽核紀錄
- 未經Report CLI驗證的外部通知及既有送達回執
- Qualification、未單獨完成 Paper 的策略、增加商品／Session、無界或盤中 Agent 選策略、提高硬上限、Risk／Broker／Execution 行為變更與 Live 所需 Operational QA 的獨立性、必需情境與失敗／unknown 判定；首次單日、固定單一策略日常 Paper 及 `rules/experimental-paper-fast-path.md` 定義的有界 Paper 策略名單，不得被不適用的完整 QA 阻止
- 未驗證策略不得進入實盤
