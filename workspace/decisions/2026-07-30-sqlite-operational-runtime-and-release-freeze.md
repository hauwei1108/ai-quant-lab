---
decision_id: sqlite-operational-runtime-and-release-freeze-20260730
created_at: 2026-07-30T21:19:29+08:00
owner: AI Hedge Fund Manager
status: approved_pending_propagation
decision_type: platform_operational_architecture
impact_scan_status: in_progress
unresolved_items: 6
scope:
  path: workspace/governance/operating-scope/ai-quant-lab-tmf-paper-1.5.0.yaml
---

# SQLite營運控制面、Release Freeze與完整週期重建

## 人類決定

基金經理人先採納規則強化、營運Skills、確定性Runtime與SQLite方案，之後對三個範圍選項
明確確認全部採A：

1. 建置期間暫停新增Paper風險，只保留零曝險與安全排程。
2. 允許Windows Task Scheduler只執行無交易權的`ops watchdog`。
3. Canary要求同一Frozen RC連續完成三個涵蓋日盤、夜盤及跨午夜的完整交易日。

## 決定

- 新增`ops` CLI，使用Python標準函式庫`sqlite3`與SQLite作為唯一Runtime協調介面。
- Agent不得直接下SQL；投資判斷仍由Investment Agents完成，外部能力仍只經既有CLI。
- SQLite只管理Release、Cycle、Schedule Claim、Lease、Heartbeat、Terminal、Dependency、
  Runtime Event、Artifact Outbox與Alert狀態，不取得投資、Risk或Broker權限。
- 每個Cycle綁定唯一`release_id`；Contract、Context、Protocol、策略、Tool、Automation、
  Risk與資料政策任一漂移時，不得納入Canary。
- 交易安全主線與Memory、Research、Audit、AI Cost、Email、Git及Live Review等非同步治理分離。
- Operational Preflight不得再以多個Scenario共用一份自行宣告`passed`的概括性Evidence。

## 即時降低風險

使用正式Codex Automation Tool將以下新風險入口設為`PAUSED`：

- `ai-quant-lab`
- `ai-quant-lab-tmf-experimental-paper-4`
- `ai-quant-lab-tmf-experimental-paper-5`

日夜盤曝險監控、狀態核對、分層強制歸零、05:00零曝險、盤後檢討、研究與Shadow不因本決定刪除。
暫停不代表平台排除日盤、夜盤或跨午夜，也不允許補跑錯過時段。

## Windows Task Scheduler邊界

Windows Task Scheduler只可執行確定性的`ops schedule watchdog`：

- 可以讀寫不含秘密的Runtime狀態、偵測缺Start／Heartbeat／Terminal及建立Alert Outbox。
- 不可啟動投資Agent、判斷行情、選策略、呼叫Risk、呼叫Broker、存取秘密或建立新風險。
- 建立排程前仍須完成CLI、Scope、測試、Preflight、Audit與Automation／Task Scheduler設定驗證。

## 不變邊界

- 台灣期貨、TMF、永豐Shioaji及日盤、夜盤、跨午夜均保留。
- Paper資金20萬元、最多一口、既有Risk絕對上限不變。
- Risk拒絕不可覆寫，Broker Tool仍是唯一券商出口。
- Live、正式帳務、CA、Simulation與正式委託維持關閉。
- SQLite資料庫不得保存API Key、Secret、個人帳號或原始收件地址。

## 生效狀態

本決定目前只完成Scope確認、Paper新風險入口暫停與實作規劃。Rules、Skills、`ops` CLI、
SQLite Migration、可執行Preflight、虛擬時間彩排、Windows watchdog與Frozen RC均尚未完成。
因此狀態維持`approved_pending_propagation`，不得宣稱新Runtime已可用、E2E完成、
Paper可恢復或Canary已開始。

## 實作計畫

`workspace/plans/sqlite-operational-runtime-1.0.0.yaml`

## 決策影響掃描

`workspace/decision-impact-scans/sqlite-operational-runtime-release-freeze-20260730-initial.yaml`

Phase 0重掃：

`workspace/decision-impact-scans/sqlite-operational-runtime-release-freeze-20260730-phase0.yaml`

Phase 0推送後重掃：

`workspace/decision-impact-scans/sqlite-operational-runtime-release-freeze-20260730-post-sync.yaml`
