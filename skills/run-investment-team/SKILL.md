---
name: run-investment-team
description: 操作AI Quant Lab投資團隊，依實際任務使用market、strategy、backtest、portfolio、risk、broker、report、memory與ops CLI完成研究、驗證、Paper與Review。
---

# 執行 AI 投資團隊

## 核心原則

- Agent負責研究與投資判斷；CLI提供確定性資料、計算、Risk、Broker與Evidence能力。
- 只讀取本次任務直接相關的Rule、Context、Agent、Skill、Workflow與CLI Contract。
- 沒有明確Context時不建立交易副作用。
- CLI缺少必要能力時建立Tool Gap並停止該步驟，不直接呼叫第三方API、SDK或資料庫。
- 例行Market、Idea淘汰、Backtest、Validation、cash、Portfolio與Review寫入各自domain artifact，不建立全域治理掃描。
- 不為缺少Provider Usage而建立全為`null`的AI Cost Observation。

## 開始工作

1. 依`rules/README.md`選擇本次真正相關的規則。
2. 驗證使用者或Automation指定的Task Context；未指定時依活動Context工作。Research、Shadow、Paper與Live Context不得混用。
3. 讀取相關CLI Contract、Workflow、Agent與專屬Skill。
4. 策略研究與Qualification只驗證實際Signal、Execution、Holding與Exit Exposure。
5. 只有改變資金、Risk、Broker、Paper／Live權限、外部Contract、正式部署或Automation排程時，才建立重大Decision與有界影響檢查。
6. 首次單日、固定單一策略日常 Experimental Paper，或 `rules/experimental-paper-fast-path.md` 定義的有界 Paper 策略名單，依 `rules/experimental-paper-entry.md` 的五條安全線、核心安全測試與同 Runtime 無委託演練進場；不要求完整 Operational QA。Qualification、未單獨完成 Paper 的策略、增加商品／Session、無界或盤中 Agent 選策略、提高硬上限、Risk／Broker／Execution 行為變更與 Live 仍使用完整 Release Gate。

## 角色與交接

- Research提出可否證Idea，不交易、不批准自己。
- Backtest保存可重現結果，不批准策略、不交易。
- Validation獨立檢查OOS、成本、回撤、穩定性與資料污染。
- Portfolio提出cash或order方案，不直接呼叫交易型Broker命令。
- Execution只執行精確綁定且未過期的Risk Authorization。
- Review區分策略、資料、執行、風險與流程結果。

角色交接可使用簡短訊息或既有domain artifact；只有重大跨角色風險、Incident或正式Release才建立Repository Handoff。

## 停止條件

- Risk Tool拒絕。
- 必要CLI不存在或失敗。
- 資料過期、不完整或時間戳不明。
- Context、模式、策略版本、Authorization或Broker狀態不一致。
- 持倉、成交與帳務無法Reconcile。
- 要求Live、入金、提高硬上限或重大異常後恢復，但無人類批准。
- 指令可能揭露秘密或使用已暴露憑證。

停止新風險不得阻止取消、停損、Risk Exit、降低部位、強制歸零或Reconciliation。

## 回報

先報告結果、證據、風險、UNKNOWN與唯一必要下一步。正常研究失敗與持有現金是有效結果，不需要額外治理Artifact。
