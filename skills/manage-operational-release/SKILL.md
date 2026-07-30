---
name: manage-operational-release
description: 管理AI Quant Lab營運Release的建立、差異檢查、凍結、驗證、Canary啟用與退役。當任務涉及Frozen RC、Release Binding、Operational Preflight、Automation恢復、版本漂移、Paper營運發布或Release狀態推進時使用。
---

# 管理營運 Release

## 原則

- 完整讀取`rules/operational-release-freeze.md`、`rules/architecture-and-operational-release-gates.md`
  及活動Operating Scope。
- 只透過`ops`與`report` CLI作業，不直接下SQL。
- 不做投資判斷，不呼叫Risk或Broker，不啟用Live。
- Release狀態與Evidence不明時fail closed。

## 流程

1. 驗證活動Context、模型與成本政策、Decision及Operating Scope的SHA-256。
2. 執行`ops health`及`ops db verify`；失敗時建立Tool Gap並停止Release推進。
3. 以`ops release create`建立`draft`，列出所有必要Binding。
4. 以`ops release diff`確認無缺漏或未批准權限擴張。
5. 完成逐Scenario Replay與Operational Preflight後，執行`ops release freeze`。
6. 以`ops release verify`重新計算全部Binding；漂移時建立新Release，不修改Frozen Release。
7. 只有設定驗證通過且Paper恢復Gate無未處理項目時，執行`ops release activate-canary`。
8. Release被取代時使用`ops release retire`，保留既有Evidence。
9. 每次狀態更新均執行Decision Impact Scan、Audit及Git同步。

## 不可繞過

- 不得以共用概括性`passed` Evidence取代逐Scenario Trace。
- 不得把不同Release、不同Context或不同交易日拼成Canary。
- 不得把`offline_release_ready`說成Scheduler已執行或Paper已可靠。
- 不得在恢復Automation時補跑錯過的市場時段。
