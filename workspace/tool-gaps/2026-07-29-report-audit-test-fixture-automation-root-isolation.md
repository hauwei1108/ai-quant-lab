---
gap_id: report-audit-test-fixture-automation-root-isolation-20260729
created_at: 2026-07-29T19:47:04+08:00
owner: Governance Review Agent
status: open_blocking_repository_sync
severity: operational_validation
---

# Report Audit測試Fixture未隔離Automation Runtime目錄

## 發現

- 版本控制同步前執行專案既有九組Tool測試，共執行278項，其中275項通過、3項失敗。
- 失敗均位於`tools.report.tests.test_report_cli.OperationalReportTests`：
  - `test_audit_verifies_evidence_and_execution_hash_chain`
  - `test_audit_verifies_nested_market_agent_tool_evidence`
  - `test_audit_requires_active_task_selector_and_mirror_to_match`
- 三項測試預期`report audit`只掃描各自的TemporaryDirectory，但`setUp`只重新綁定部分Automation路徑，沒有重新綁定`AUTOMATION_WATCHDOG_ROOT`及`AUTOMATION_CONTROL_PLANE_ROOT`。
- 本輪真實Runtime已建立Watchdog與Control Plane產物；測試中的Audit因此跨出Fixture讀取Repository產物並回傳Exit Code 5。
- 同一Repository的正式`report audit --cycle 2026-07-29`已完成1,734項檢查、0項失敗及4項既有非阻塞歷史缺口。這不表示測試失敗可被忽略，兩者驗證的是不同邊界。

## 影響

- 本輪投資、Paper帳戶、Risk、Broker、委託、部位與Live權限不受影響，帳戶維持零曝險。
- 依`workflows/governance/version-control-sync.md`，測試失敗阻擋本輪Repository commit與push；目前狀態為`pending_commit`。
- 不得刪除或搬移真實Watchdog、Control Plane及其他不可變Evidence以讓測試通過。
- 不得把未隔離Fixture的失敗冒充成全套測試通過。

## 所需修復

使用者另行批准平台開發後，由Governance Review更新`OperationalReportTests.setUp`／`tearDown`，完整保存並重新綁定所有會被`command_audit`讀取的Automation Root，加入Repository內存在真實Runtime產物時的隔離回歸測試，再執行全套Tool測試、Audit與Decision Impact固定點。修復不得改變Report正式Audit、Risk、Broker、Automation排程或Live權限。

## 證據

- 測試命令：`python -m unittest tools.market.tests.test_market_cli tools.strategy.tests.test_strategy_cli tools.backtest.tests.test_backtest_cli tools.portfolio.tests.test_portfolio_cli tools.portfolio.tests.test_paper_flow_e2e tools.risk.tests.test_risk_cli tools.broker.tests.test_broker_cli tools.report.tests.test_report_cli tools.memory.tests.test_memory_cli`
- 測試結果：`Ran 278 tests`、`FAILED (failures=3)`。
- 測試Fixture：`tools/report/tests/test_report_cli.py`
- 正式Report實作：`tools/report/bin/report.py`
- 正式Audit：`reports/audit/2026-07-29/audit-a5561392ea34.json`
