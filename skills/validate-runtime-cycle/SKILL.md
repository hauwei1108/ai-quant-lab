---
name: validate-runtime-cycle
description: 驗證AI Quant Lab單一Runtime Cycle的Release一致性、實際Exposure Scope、Schedule Terminal、Dependency、Artifact與Readiness。當任務涉及漏跑、重複觸發、Cycle完成度、Canary資格、全現金週期或營運E2E證據時使用。
---

# 驗證 Runtime Cycle

## 原則

- 完整讀取`rules/runtime-cycle-integrity.md`與活動Automation Contract。
- 只透過`ops`與`report` CLI讀取或封存狀態，不直接下SQL。
- 分開判斷`offline_verified`、`configuration_verified`與`runtime_verified`。
- 全現金可以成功，但不能省略該Release實際Exposure Scope內的required Schedule與對帳證據。
- Canary累積前必須存在獨立Operational QA的事前Test Plan與`passed`判定；不得事後回填。

## 流程

1. 取得目前`Asia/Taipei`時間、`release_id`、`cycle_id`與交易日。
2. 執行`ops release verify`，確認Cycle綁定的Release沒有漂移。
3. 執行`ops cycle status`與`ops dependency status`。
4. 逐一核對該Release實際Exposure Scope內的required Schedule；只有涉及夜盤或跨午夜時才要求相應證據：
   - 唯一Claim及合法Attempt；
   - Start、Heartbeat、Terminal與截止時間；
   - Outcome及Transaction State符合Contract；
   - Artifact路徑及SHA-256可驗證。
5. 執行`ops evidence verify`與帶入同一Release `canary_entry` QA Decision的
   `report automation-readiness`。
6. 只有全部通過時執行`ops cycle finalize`；否則保存明確缺口並維持`failed_closed`
   或尚未完成狀態。
7. Canary計數前確認獨立Operational QA、連續交易日與同一Frozen Release；失敗、QA缺失或Release改變時歸零。
8. 達到週期門檻只建立候選；必須另有`operational_ready` QA Decision才可升級Release。
9. 封存必要Runtime Report；只有重大Incident或正式Release阻塞才建立Handoff。

## 停止條件

- Mixed Release或任一Binding漂移。
- required Session沒有交集Evidence。
- Claim、Lease、Terminal、Dependency或Artifact不明。
- 準時Terminal但語意失敗。
- Legacy或補造Evidence被拿來計入Canary。
- QA Agent與Release建置者為同一Actor，或正式Automation Runtime Smoke／獨立告警Evidence缺失。
