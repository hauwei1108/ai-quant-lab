---
gap_id: operational-qa-release-gate-cli-enforcement-20260731
created_at: 2026-07-31T09:11:56+08:00
reported_by: Operational QA Agent 建置工作
workflow: workflows/governance/operational-qa-release-gate.md
step: 將獨立QA結果綁入Canary啟用與Readiness
status: open_blocking_new_canary
severity: critical
authority_effect: none
---

# Operational QA Release Gate CLI 強制驗證缺口

## 已具備

- 獨立Operational QA Agent角色與權限邊界。
- 事前版本化QA Test Plan模板。
- 正式Automation Runtime Smoke、故障注入、告警、日盤／夜盤／跨午夜E2E及回歸SOP。
- `passed`、`failed`、`unknown`的失敗關閉判定。

## 缺少的確定性能力

目前`ops release activate-canary`只驗證既有Operational Preflight與設定證據，尚未：

- 驗證QA Test Plan在執行前已建立並已雜湊固定；
- 驗證QA建置者與Release建置者不是同一Actor；
- 驗證QA Decision為`passed`且綁定同一Release、Scope、Contract、Definition、Context及Policy；
- 驗證正式Automation同身分Runtime Smoke、No-Cycle Watchdog、獨立告警與完整E2E證據；
- 讓`report automation-readiness`及Audit拒絕缺少或漂移的QA綁定。

## 阻塞效果

- 新QA Agent可以制定計畫、執行既有CLI驗證並輸出拒絕判定。
- 在上述能力完成前，不得用人工文件、Agent文字或互動式Shell通過來啟用新Canary。
- 現有`tmf-paper-rc-20260730-4`建立及啟用時沒有事前QA Test Plan，不得回填或計入新QA Gate；
  後續必須建立新Release。
- 本缺口不授予或修改策略、資金、Risk、Broker、Paper範圍或Live權限。

## 建議修復順序

1. 先定義`report operational-qa`的Plan／Decision不可變Schema與驗證契約。
2. 讓`ops release freeze`綁定事前QA Plan SHA-256。
3. 讓`ops release activate-canary`要求同一Release的獨立QA `passed` Decision與全部Evidence。
4. 讓Readiness與Audit拒絕缺少、非獨立、漂移、回填或跨Release QA證據。
5. 加入正向、篡改、自我驗收、缺Evidence、失敗／unknown及既有Release回填拒絕測試。
