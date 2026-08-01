---
decision_id: rc15-release-candidate-governance-audit-boundary-20260801
created_at: 2026-08-01T17:11:04+08:00
owner: AI Hedge Fund Manager / Release Manager
status: approved_in_progress
decision_type: operational_release_candidate
impact_scan_status: in_progress
unresolved_items: 5
---

# 建立 RC15，驗證唯一 Audit 收據與正式 Automation 身分

## 決定

`tmf-paper-rc-20260801-14` 維持 `retired`，不得原地修改或重用。依既有授權與 Release
Workflow 建立全新候選 `tmf-paper-rc-20260801-15`，版本為 `2.7.0-rc15`。

RC15 納入 Report 1.28.0 候選修復：同一個 Release-scoped Audit 的每次呼叫都必須產生唯一、
不可變的 Artifact Path 與 Run Receipt；Owner 與獨立 QA 重跑時，兩份收據的
`audit_identity_sha256` 必須相同，而 `audit_id`、`run_id` 與 Artifact Path 必須不同。

RC15 使用全新的 Automation Contract、零交易 Operational QA Prompt、PAUSED Candidate Definition
與 32 個日盤／夜盤／跨午夜 Scenario。候選 Definition 與離線 Replay 只證明離線一致性；正式
Automation 控制面尚未建立或驗證，不能冒充 Runtime Identity Receipt。

## 安全邊界

- Operating Scope、TMF、Paper 資金新台幣 20 萬元、日盤／夜盤／跨午夜與既有 Risk 限額不變。
- 不啟用 Automation、Canary、Watchdog、Paper 新風險或 Live。
- 不呼叫 Market 投資分析、Portfolio、Risk、Broker、Simulation 或 Live。
- 禁止直接修改 Automation TOML；正式控制面只能建立 PAUSED、零交易 QA Definition。
- 禁止讀取、複製、刪除、改寫或提交受保護 RC8 Trace 原文；其他 quarantine、unsafe、raw token
  或 non-qualifying Evidence 只能引用安全索引。
- GitHub Issues #2、#5、#7、#8 維持開啟；Owner 不得自行關閉或放行。

## 必須完成的 Gate

1. 建立 RC15 Release Manifest，綁定 Report 1.28.0、Ops Builder Preflight、候選 Definition、
   版本化回歸 Inventory、治理 Metadata 與全部原生 Trace，執行 `ops release create/diff/verify`。
2. 完成 Report Operational Preflight、完整回歸、UTF-8／秘密／`.env` 掃描與 Release-scoped Audit。
3. 由未參與 RC15 建置的 Operational QA Agent 先建立並凍結事前 Test Plan。
4. 由未參與 Report 修復的獨立治理 QA 重跑同一 Audit，驗證唯一收據與穩定 Audit Identity。
5. 只在正式 Automation 控制面能力可驗證時建立 PAUSED、零交易 QA Automation，取得完整 Runtime
   Identity Receipt；若能力仍缺失，保持 blocked／failed_closed。
6. 執行最終 Decision Impact Rescan，直到 `unresolved_items: 0`，再做精確 commit／push。

