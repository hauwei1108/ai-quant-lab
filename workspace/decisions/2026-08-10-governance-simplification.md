# AI Quant Lab 第一批治理減法決定

- decision_id: governance-simplification-20260810
- decided_at: 2026-08-10T21:31:11+08:00
- decision_source: AI Hedge Fund Manager本次對話明確批准
- status: approved

## 決定

1. 例行Market、Idea淘汰、Backtest、Validation、cash、Portfolio與Review不建立全域Decision Impact Scan。
2. 策略與Paper Qualification依實際Signal、Execution、Holding、Exit Exposure驗證；平台Session能力另於Operational Release驗證。
3. Research中間稿、例行Report與Runtime observation不各自觸發commit／push；Source、Policy、Context、Strategy Version與Release在里程碑集中同步。
4. 相同安全要求只保留一個活動來源；已由Risk、Broker、Runtime或Reconciliation執行的控制不再用重複文件阻擋日常工作。
5. 只有可能送單、取消、改變Risk／Broker、正式排程、交易Runtime部署或Paper／Live權限的變更才進完整Operational QA。
6. 移除沒有Runtime caller的父子Thread編排治理程式，以及QA Finding的額外Issue治理角色。
7. 沒有Provider Usage Evidence時不建立全為`null`的AI Cost Observation。

## 保留的安全邊界

Risk拒絕不可覆寫、Broker唯一出口、Secret不得進Repository、Execution Authorization、冪等與狀態查詢、停損／取消／強制歸零、Snapshot／Reconciliation、正式Runtime身分、Live預設關閉及人類Live批准全部保留。

## 歷史相容

既有Decision、Impact Scan、Handoff、QA、Release、Audit與Evidence保持唯讀。被歷史Release以路徑與SHA綁定的舊治理檔保留原內容，但從活動入口移除，不供新工作引用。
