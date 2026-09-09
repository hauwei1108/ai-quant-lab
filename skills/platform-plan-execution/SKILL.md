---
name: platform-plan-execution
description: 依 Development、Milestone Verification、Operational Release 三階段執行 AI Quant Lab 平台變更，讓驗證成本與實際副作用成比例。
---

# 平台規劃與執行

1. 讀取 `AGENTS.md` 的「任務主線不可被旁支劫走鐵律」、`rules/platform-development-verification-stages.md`與本次直接相關 Contract，依 `workflows/platform/plan-to-execution-model-separation.md`執行。
2. 先在對話固定使用者目標與可觀察的完成條件，完成最短可行性調查；在實作與部署前指出真正阻塞目標的缺口及尚未決定的重大選擇。
3. 新架構、Runtime、部署、資料庫、外部 Contract或不可逆 Migration需要尚未取得的人類決定時，只停止相依部分。已批准方案與 Module 內部實作直接執行，不重問同一授權。
4. Development只處理有直接依賴證據的必要 write set，說明禁止範圍、目標測試與完成差距；旁支留 ISSUE。
5. 多 Agent並行時 write set不得重疊，共享 Contract由單一 Agent修改；父 Agent重新讀取 diff並驗證。
6. Milestone集中執行完整相關測試、Review與Git同步；部署前整合必要變更，失敗先診斷與驗證復原，不以連續切版代替定位原因。
7. 可能產生交易副作用或正式部署時，先依 `rules/experimental-paper-fast-path.md`判斷適用分流；符合條件者沿用有界驗證，其餘依 Operational Release與獨立QA。不得因本入口要求完整平台驗收而覆蓋既有快速通道。

不建立 Parent Report schema、Handoff SHA binding、fanout batch、commit／remote equality或另一套編排狀態機。Agent回報不能取代父 Agent對實際 diff與測試的驗證。

交付先核對指定對象是否達成原定完成條件，再描述技術步驟。旁支修復、舊服務恢復或部署成功，未滿足原目標時不能代替交付；原目標僅是安全回滾或恢復服務時，驗證其完成即可結案。這是 Agent 執行規範，並非能攔截互動式對話輸出的程式 Hook。
