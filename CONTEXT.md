# AI Quant Lab

AI Quant Lab 支援 Owner 的個人量化交易。Agent 協助研究、開發與證據判讀；固定策略由確定性 Runtime 執行，AI 額外判斷以可重現比較決定是否有價值。這份文件只固定領域語言，不描述程式實作。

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
由已取得實驗准入的凍結策略版本組成的有界名單；每條策略都有明確商品、時段、持倉與風險規則。每個策略在適用時段開盤前依自己的凍結規則判斷多／空／不做，各自 1 口、各自記帳停損，帳戶只持淨部位；程式執行後續進場與退出條件。Context 的 `maximum_total_contracts` 與 `maximum_planned_loss_twd` 是每個策略的上限（欄位名沿用），帳戶合計上限在 Portfolio Policy。首次候選不必先有 Paper 成交；完成交易觀察、研究准入與 Live 資格分開記錄，盤中不得任意換策略。
_Avoid_: 全策略庫、未凍結規則清單、盤中任意換策略

**暫定 Paper 候選（Provisional Paper Candidate）**：
成本、資料、規則與風險皆可驗證，但歷史交易次數、近期樣本或成本後表現仍有限制的凍結策略版本；限制必須如實揭露，但不取代 Simulation Paper 對真實資料、委託與退出的觀察，也不因此取得正式 Qualification 或 Live 權限。
_Avoid_: 回測為正就上 Paper、低標合格策略

**多日策略路線（Multi-day Strategy Lane）**：
允許策略依事前凍結規則跨 Session、跨午夜或跨週末持有的獨立 Paper／Risk 路線；它與日內策略共用 Market Regime 證據，但使用自己的持有、週末、換月、停損與退出規則。
_Avoid_: 取消每日歸零、把日內 Paper 直接改成跨夜

**跨週期避險互動（Cross-horizon Hedge Interaction）**：
日內策略以相反方向暫時降低既有多日部位，並在完整日盤結束後依固定硬閘門決定是否恢復原部位的組合行為；它是一個需要聯合回測的新策略互動，不是兩條獨立績效的簡單相加。
_Avoid_: 同帳戶獨立多空、免費避險

**Live-ready 候選（Live-ready Candidate）**：
研究、Paper、重驗與營運準備已完成，可提交一份精確 Live Experiment Phase 方案等待人類批准的策略版本；此狀態本身沒有真實下單權。
_Avoid_: 自動 Live、Paper 畢業即實盤

**確定性 Runtime（Deterministic Runtime）**：
依已批准的投資政策租約與固定 Tool Contract 計算訊號、執行風控、委託、對帳、排程與 Evidence 的執行主體；它不做投資判斷。
_Avoid_: 投資 Agent、Codex 排程

**端到端營運完成（End-to-end Operational Completion）**：
一項投資或平台營運工作所實際影響的授權、輸入、觸發、決策、執行、安全、留證與使用者可觀察結果，都已到達約定終態；單一 Module、內層命令或中間 Artifact 成功不代表整體完成。
_Avoid_: 編譯成功即完成、Agent 有輸出即完成、Workflow 綠燈即完成

**Broker Gateway**：
在正式執行環境中，承接確定性 Runtime 的固定 Broker／即時行情 Tool 請求，並維持 Broker Tool 為唯一券商出口的受限邊界；它不授予交易權限，也不是公開服務。
_Avoid_: 公開 Broker API、任意遠端 Shell、交易權限開關

**保底策略（Fallback Strategy）**：
當主要策略不適用但仍符合資格與風控時可被租約配置的預先驗證策略；現金仍是有效且不可被繞過的退路。
_Avoid_: 保證獲利策略、強制交易策略

**實盤實驗階段（Live Experiment Phase）**：
以明確資金、停止線與重新批准條件界定的一次實盤試驗；停止後追加資金或恢復實盤屬於新的階段。
_Avoid_: 永久實盤授權、虧損後自動補資金
