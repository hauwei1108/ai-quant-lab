---
decision_id: intraday-state-driven-cadence-20260727
created_at: 2026-07-27T09:52:01+08:00
owner: AI Hedge Fund Manager
status: approved
decision_type: workflow_and_automation_cadence
impact_scan_status: completed
unresolved_items: 0
---

# TMF盤中監控改為狀態驅動

## 建議

將TMF Experimental Paper盤中監控由「所有交易日每5分鐘喚醒」改為：

- `flat`、零submitted委託且零開放部位時，只在08:45與13:45執行狀態閘門。
- 存在submitted委託或開放Paper部位時，啟用每5分鐘的曝險監控。
- 盤前建立Paper委託後必須啟用曝險監控；盤中狀態閘門負責再次核對並修復Automation狀態。
- 盤後完成結算、歸零與對帳後，必須暫停曝險監控；若異常未解除則不得聲稱安全停用。

## 證據

- 2026-07-27盤前Signal為`flat`，Portfolio持有現金，submitted、filled及open position皆為0。
- 今日連續盤中Run皆重複得到`no_exposure`，沒有呼叫Market、Risk或Broker Tool，新增的只有相同狀態心跳。
- 目前日盤08:45至13:45每5分鐘約有61次監控機會；無曝險日改為兩次狀態閘門可減少約96.7%的盤中Agent喚醒。

## 風險與替代方案

- 風險：Automation狀態若未依委託／部位切換，可能漏掉Paper曝險監控。
- 控制：盤前、08:45狀態閘門與盤後形成三個獨立核對點；任何委託／部位存在但五分鐘監控未啟用，都視為重大營運異常並建立Outbox。
- 控制：本決定不改變五分鐘曝險監控、Risk Tool、停損、對帳、Context、資金、商品或Live權限。
- 替代方案：維持每5分鐘固定喚醒，安全簡單但在`flat`日浪費大量Token。

## 批准後影響

- 建立新版Experimental Paper Protocol，明確區分零曝險與有曝險頻率。
- 更新盤前、盤中、盤後Workflow及相關Automation Prompt。
- 新增每日08:45與13:45的狀態閘門Automation `ai-quant-lab-tmf-experimental-paper-2`。
- 既有每5分鐘Automation改為曝險專用，今天因零曝險先暫停。
- 更新Tool Registry及新版Observation；Context、Mandate、Risk Policy、策略規則與Live Gate不變。

## 決策影響掃描

- 掃描紀錄：`workspace/decision-impact-scans/intraday-state-driven-cadence-20260727.yaml`
- 需要同步：Protocol、三個Daily Workflow、四個Automation、Tool Registry、新版Observation、測試與Audit。
- 不需修改及理由：Context、Mandate、Risk Policy、策略與CLI契約不變；只有Agent喚醒與監控編排改變。
- 受影響雜湊與Automation：
  - Protocol 6.0.0：`312a672c067e3c15020405f396b5500755d91011a63f0d0776449cc6bc82a2ed`
  - Observation v6：`dd61fddcb7726edc70e124201d6f35e353fe2b4acf168dc1d183e90256a51b6e`
  - 狀態閘門Automation：`d3dce1df3b7c21c66a4392ca6fbd1412d37946266919f5033ec4b1602a02adf2`
  - 曝險監控Automation：`16f4c744581e1373274d801b3f41bf74d823a38f3e11105b1f912661c03e1737`
  - 盤前Automation：`43e11d70b08ff684afb456e0201d9161c7096fbfb4f512615204d16206fe5c86`
  - 盤後Automation：`2172211cd2b0565e70ec5386c6edbc94e5156523fe7f9af76221a5839c6678ad`
- 測試與Audit：189項Tool測試通過；376個YAML與273個JSON完成解析；4個Automation契約驗證通過；Audit 1,060項檢查、0個新失敗、4個非阻擋歷史缺口。
- 第二次掃描結果：實際建立的狀態閘門ID由Codex產生為`ai-quant-lab-tmf-experimental-paper-2`，已同步全部引用；初始通用unittest discovery得到0項，改以逐檔載入八個正式測試檔後確認189項全部通過。重新掃描未發現未同步影響。
- 未處理項目：0。首次13:45狀態閘門自動執行與未來非flat啟停屬後續營運證據，不是本次同步缺口。

## 人類決定

2026-07-27使用者明確指示「現在就處理」，批准採用狀態驅動盤中監控。
