# 營運發佈 Preflight Workflow

## 目的

在任何排程、Paper或Live啟用前，以版本化情境矩陣區分離線驗證、設定驗證、
Runtime驗證與投資驗證。

## 步驟

1. 讀取`rules/architecture-and-operational-release-gates.md`與活動 Scope。
2. 以`workspace/templates/operational-preflight.yaml`建立 Manifest，並由獨立Operational QA Agent
   以`workspace/templates/operational-qa-test-plan.yaml`建立事前測試計畫，再執行
   `report operational-qa-plan --plan <qa-plan.yaml>`封存不可變Plan。
3. 所有最低離線情境必須標記`passed`並引用Repository內 Evidence與SHA-256。
4. 執行：
   - `report operational-preflight --manifest <manifest> --target offline_release`
   - 需要啟用Paper Runtime時再執行
     `report operational-preflight --manifest <manifest> --target paper_runtime`
5. `offline_release_ready`只允許程式、規則、Prompt及測試發佈，不得啟用Canary或宣稱排程已執行。
6. 依`workflows/governance/operational-qa-release-gate.md`完成正式Automation同身分Runtime Smoke、
   故障注入、獨立告警及日盤／夜盤／跨午夜E2E；只有`canary_entry: passed` QA Decision才可啟用Canary。
7. 真實Canary達門檻後，由獨立QA以`operational_ready` Result執行
   `report operational-qa --result <qa-result.yaml>`；Paper Runtime Manifest必須引用此Decision，
   且其Frozen Plan必須與全部Readiness引用的`canary_entry` Decision相同。
8. `runtime_canary_pending`表示真實完整週期或`operational_ready` QA Evidence不足；維持cash並等待未來週期。
9. `operational_ready`只代表營運流程時效完整；策略與Live仍走各自Gate。
10. Tool Gap、Context、Policy、Automation Prompt、QA Test Plan或情境矩陣改變時建立新Manifest，
   舊結果不得沿用。
11. 若首次Result封存後，來源檔才完成定稿而造成SHA-256漂移：
   - 不得刪除、改寫或覆蓋原Result。
   - 先以相同Manifest身分與完全相同非雜湊內容重新執行`operational-preflight`。
   - 僅可用`report operational-preflight-supersede --superseded-result <old.json> --corrected-result <new.json>`建立唯一、不可變、零權限的更正鏈。
   - 情境、判定、Target、資金、Risk、Broker、Paper或Live內容有任何差異時停止，不得使用Supersession。

## 停止條件

- Scope尚未確認。
- 必需情境缺失、失敗或Evidence雜湊不符。
- 權限聲明顯示資金、Risk、Broker或Live被未批准地擴張。
- Runtime Handler未知、完整週期不足或Readiness不完整。
- `operational_ready` QA Decision缺少、不是`passed`、跨Release、跨Plan或Evidence漂移。
- QA獨立性、正式Automation同身分Runtime Smoke、No-Cycle Watchdog、獨立告警或日夜盤／跨午夜E2E未通過。
- 憑證曾暴露且正式Broker寫入／Live前尚未確認輪替。
