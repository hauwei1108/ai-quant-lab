---
name: manage-operational-release
description: 管理AI Quant Lab營運Release的建立、差異檢查、凍結、驗證、Canary啟用與退役。當任務涉及Frozen RC、Release Binding、Operational Preflight、Automation恢復、版本漂移、Paper營運發布或Release狀態推進時使用。
---

# 管理營運 Release

## 原則

- 先依 `rules/experimental-paper-fast-path.md` 判斷日常 Paper 與有界修復。符合者使用新的 exact-image Release／Context、同 Runtime 演練及 `activate-experimental-paper`；安全修復仍須獨立檢視。以下 Freeze／完整 QA 流程用於實質新增或改變交易／風險能力，不將有界修復重新套回完整平台驗收。

- 完整讀取`rules/operational-release-freeze.md`、`rules/architecture-and-operational-release-gates.md`
  及活動Operating Scope。
- 只透過`ops`與`report` CLI作業，不直接下SQL。
- 不做投資判斷，不呼叫Risk或Broker，不啟用Live。
- Release狀態與Evidence不明時fail closed。
- Release建置者不得同時擔任Operational QA Agent。

## 流程

1. 驗證活動Context、模型與成本政策、Decision及Operating Scope的SHA-256。
2. 執行`ops health`及`ops db verify`；失敗時建立Tool Gap並停止Release推進。
3. 以`ops release create`建立`draft`，列出所有必要Binding。
4. 以`ops release diff`確認無缺漏或未批准權限擴張。
5. 完成逐Scenario Replay、Operational Preflight及`report operational-qa-plan`後，以
   `ops release freeze --qa-plan <artifact>`凍結Release。
6. 以`ops release verify`重新計算全部Binding；漂移時建立新Release，不修改Frozen Release。
7. 只有設定驗證、正式Automation同身分Runtime Smoke、故障告警、Release實際Exposure Scope E2E及
   Operational QA `canary_entry`判定全部通過，且Paper恢復Gate無未處理項目時，以
   `ops release activate-canary --qa-decision <artifact>`啟用。
8. 依事前QA Plan所定週期與故障情境累積Canary Evidence，不自動升級；取得`operational_ready` QA Decision後才執行
   `ops release promote-operational-ready --qa-decision <artifact>`。
9. Release 被取代時使用 `ops release retire`；營運主紀錄保留於 SQLite，Repository 匯出物在退役後移出目前工作樹，歷史由 Git 或明確外部備份保存。
10. 在Release里程碑集中執行直接相關Audit與Git同步；不為每次狀態更新建立全域掃描。

## 不可繞過

- 不得以共用概括性`passed` Evidence取代逐Scenario Trace。
- 不得把不同Release、不同Context或不同交易日拼成Canary。
- 不得把`offline_release_ready`說成Scheduler已執行或Paper已可靠。
- 不得由Release建置者自行宣告QA通過，也不得用互動式Shell成功取代正式Automation Runtime Smoke。
- 不得在恢復Automation時補跑錯過的市場時段。
