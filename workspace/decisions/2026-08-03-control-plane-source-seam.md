---
decision_schema_version: 1
decision_id: control-plane-source-seam-20260803
created_at: "2026-08-03T09:47:31+08:00"
owner: AI Quant Lab Agent（平台開發模式）
status: blocked
decision_type: platform_architecture_refactor
impact_scan_status: blocked
unresolved_items: 2
authority_effect: none
investment_decision: false
risk_approval: false
execution_authorization: false
paper_expansion_permitted: false
live_effect: none
---

# Automation Control Plane Source Seam

使用者已同意在目前 Paper freeze 與 zero-transaction 邊界內進行重構。本決定只改內部 implementation 的責任邊界，不改變任何投資、Risk、Broker、Paper、Live 或 Automation 權限。

## 架構決定

建立一個深模組 `tools/common/automation_control_plane.py`，負責 Automation control-plane identity 的 deterministic byte snapshot、hash variant、Registry lookup、configured status normalization 與 binding checks。`report` 與 `ops` 只透過 adapter 將 CLI-specific error code、路徑政策與既有 evidence schema 接入。

所有解析都必須帶有明確 source kind：

- `main_registry`：現行營運控制面；正式 Runtime identity 只能以此來源判斷，不能由候選 Release snapshot 取代。
- `release_snapshot`：候選 Release 的 frozen Registry snapshot；離線 candidate evidence 只能在明確傳入該 snapshot 與 `release_id` 時使用，不能 fallback 到 main Registry。

候選來源與現行來源不得跨來源拼接。歷史 immutable evidence 不回寫；既有 CLI invocation、JSON envelope、exit／error behavior、SHA-256 binding 與 fail-closed 意義保留。

## 邊界與不變條件

- Operating Scope、required Session（day、night、cross_midnight）、active Context、Risk／Broker policy 與 strategy lifecycle 不變。
- `tools/REGISTRY.yaml` 不由本次重構修改；PAUSED／freeze 狀態不改，任何 Automation 不啟用。
- `runtime_verified`、`configuration_verified`、`investment_validated` 仍是不同 gate；離線 candidate source 的通過不代表 Scheduler runtime 或 Paper ready。
- 正式 Runtime path 仍只接受 formal control-plane evidence 與 main Registry，且不因本次重構新增風險。

## 影響與驗證

初始 decision-impact scan：`workspace/decision-impact-scans/control-plane-source-seam-20260803-initial.yaml`。

實作遷移與離線驗證已完成：相關測試共 421 個通過，`ops health` 與 `ops db verify` 通過；以 RC23 candidate Registry snapshot 重播時，`configuration_verified: true`、`runtime_verified: false`、`new_risk_permitted: false`。正式 Runtime 仍固定使用 main Registry，未啟用任何 Automation。

目前仍有兩個不應被程式重構偷偷吸收的 unresolved items：

1. `report audit --cycle 2026-08-03` 仍發現既有 current／legacy integrity failures，包含 RC21 QA evidence 與歷史 RC8／QA artifact binding；immutable evidence 不得回寫。
2. Frozen RC22 的 `tool.ops` producer SHA 因本次正常重構改變，舊 Release 必須維持 failed closed；若要進入 Automation／Paper，必須另建新 Release、事前 QA Plan、獨立 Operational QA 與 required Session gate。

最終 decision-impact scan：`workspace/decision-impact-scans/control-plane-source-seam-20260803-final.yaml`。因此本決定維持 `blocked`，不構成 `operational_ready`、Paper 啟用或任何新風險批准。
