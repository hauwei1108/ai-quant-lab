# AI Quant Lab

AI Quant Lab 是由投資 Agent 提出受治理的投資政策、並由確定性 Runtime 執行與留證的投資作業系統。這份文件只固定領域語言，不描述程式實作。

## Language

**投資 Agent（Investment Agent）**：
依市場證據、策略資格與治理政策提出投資配置的角色；它不直接繞過 Risk Tool 或 Broker Tool 逐筆下單。
_Avoid_: 交易機器人、自由下單 Agent

**投資政策租約（Investment Policy Lease）**：
有版本、有效期限與風險上限的策略配置授權，包含可用策略、權重、禁交易條件、失效條件與到期時間。
_Avoid_: AI 訊號、無期限策略建議

**策略組合（Strategy Ensemble）**：
同一投資政策租約內，由多個已具資格策略及現金選項構成的候選集合。
_Avoid_: 每日任選策略、看完訊號再挑答案

**Paper 策略名單（Paper Strategy Roster）**：
同一商品、Session、硬風險與執行邊界內，由已各自完成 Experimental Paper 觀察的策略及 cash 組成的有界名單；投資 Agent 可在開盤前依 Regime 選一個，盤中不得換策略。
_Avoid_: 全策略庫、未測策略清單、盤中任意換策略

**確定性 Runtime（Deterministic Runtime）**：
依已批准的投資政策租約與固定 Tool Contract 計算訊號、執行風控、委託、對帳、排程與 Evidence 的執行主體；它不做投資判斷。
_Avoid_: 投資 Agent、Codex 排程

**Broker Gateway**：
在正式執行環境中，承接確定性 Runtime 的固定 Broker／即時行情 Tool 請求，並維持 Broker Tool 為唯一券商出口的受限邊界；它不授予交易權限，也不是公開服務。
_Avoid_: 公開 Broker API、任意遠端 Shell、交易權限開關

**保底策略（Fallback Strategy）**：
當主要策略不適用但仍符合資格與風控時可被租約配置的預先驗證策略；現金仍是有效且不可被繞過的退路。
_Avoid_: 保證獲利策略、強制交易策略

**實盤實驗階段（Live Experiment Phase）**：
以明確資金、停止線與重新批准條件界定的一次實盤試驗；停止後追加資金或恢復實盤屬於新的階段。
_Avoid_: 永久實盤授權、虧損後自動補資金
