# 營運發佈 Preflight Workflow

## 觸發條件

Qualification、未單獨完成 Paper 的策略、增加商品／Session、無界或盤中 Agent 選策略、提高硬上限、改變 Risk／Broker／Execution 行為或改變 Live 權限時執行。首次單日、固定單一策略日常 Experimental Paper，或 `rules/experimental-paper-fast-path.md` 定義的有界 Paper 策略名單，改走輕量入口，不執行本完整 Preflight。

## 步驟

1. 確認人類已批准的市場、商品、資金、權限與部署Scope。
2. 固定實際執行的executable、Runtime config、Context、Strategy、Risk、Broker與Automation／部署身分。
3. 建立與該Release實際Exposure Scope相符的情境清單；不加入不可能發生的Session。
4. 執行直接相關離線測試、秘密掃描、Rollback與故障安全檢查。
5. 由未參與建置的Operational QA依`operational-qa-release-gate.md`執行正式Runtime Smoke、故障恢復與E2E。
6. `failed`或`unknown`阻止受影響Canary與新風險；不阻止取消、停損、降低部位、強制歸零或Reconciliation。

## 證據限制

- 離線測試只證明`offline_verified`。
- 設定一致只證明`configuration_verified`。
- 正式執行身分與Runtime結果才可證明`runtime_verified`。
- Runtime QA不證明策略Edge或Live資格。

必要Binding改變時建立新Release；一般治理文件、報告、Handoff、Audit lifecycle或成本Observation變更不使Release失效。
