# AI Quant Lab Architecture Overview

本文件描述 AI Quant Lab 的穩定架構責任邊界。它用來避免把 Agent、Go Operational Runtime、CLI Tool 或 Operational QA 誤認為同一層。

實際能力、版本與驗證狀態以 repository 當前程式碼、`tools/REGISTRY.yaml`、活動 Context／Policy，以及明確批次的 Operational QA 結果為準。Git 歷史中的 Release 或 Evidence 不代表目前仍生效。

## 1. 架構總覽

```text
┌─────────────────────────────────────────────┐
│ Human / AI Hedge Fund Manager              │
│ 任務、政策、重大批准、首次 Live 批准          │
└─────────────────────┬───────────────────────┘
                      │
                      ▼
┌─────────────────────────────────────────────┐
│ AI / Agent Control Plane                   │
│ Research / Market / Portfolio / Review     │
│ Memory / Governance / Execution authority  │
│ Skills / Prompts / Decisions               │
└─────────────────────┬───────────────────────┘
                      │
          Context / Policy / Decision
          Manifest / Release Binding
                      │
                      ▼
┌─────────────────────────────────────────────┐
│ Go Operational Runtime                     │
│ Cycle / Policy Lease / State               │
│ Strategy Runtime Caller / Manifest         │
│ Event Chain / Paper Runtime                │
│ Reconciliation / Alert / Linux Container   │
└─────────────────────┬───────────────────────┘
                      │
                      ▼
┌─────────────────────────────────────────────┐
│ Deterministic Tool Plane                   │
│ market / strategy / backtest / portfolio   │
│ risk / broker / report / memory / ops      │
└─────────────────────┬───────────────────────┘
                      │
                      ▼
┌─────────────────────────────────────────────┐
│ External Systems                           │
│ FinMind / Shioaji / TAIFEX / notifications │
└─────────────────────────────────────────────┘

Operational QA / Release Gate 橫跨 Control Plane、Runtime Plane 與 Tool Plane，
負責獨立驗證正式營運身分、Runtime、告警、Evidence 與 E2E。
```

## 2. Control Plane：Agent 負責想與決定

Agent 適合處理非確定性工作：

- 市場與策略研究。
- 假設、Evidence 與 Regime 判讀。
- Portfolio 最終判斷。
- Review、Memory 與治理決策。
- 決定是否維持現金、建立 Candidate、進入下一生命週期或要求人類批准。
- 產生 Runtime 可執行的版本化 Context、Policy、Decision、Manifest 或其他治理輸入。

Agent 不是常駐交易迴圈的同義詞。Skill 與決策 prompt 描述 Agent 的工作程序，不代表所有營運步驟都必須由 LLM 持續輪詢執行。

## 3. Runtime Plane：Go 負責持續且可恢復地執行

Go Operational Runtime 承接需要長時間、低歧義、狀態化、可恢復與可稽核的營運工作。

Runtime 在同一台 Paper 主機（AWS 台北的專用 EC2，2026-10-27 決定）上分成三個明確環境：

- `development`：按需工具與候選驗證，不掛 Broker socket。
- `paper`：日常 Experimental Paper，獨立 SQLite、Context、排程與 Simulation Broker socket。
- `live`：獨立 SQLite 與工作目錄；目前只有預設停止、零權限、無 Secret／Broker socket 的骨架。

Paper release 可以建置新的 Image；Live skeleton 不能重建映像，只能由 Owner 以 `aiql-agent-paper stage-live` 接收目前 Paper 使用的同一 exact image ID，而且永不啟動。Live 啟用、獨立 Broker、風險設定及日常排程仍需未來另案批准。

目前架構演進包含：

- Runtime Cycle 與狀態基礎。
- Policy Lease。
- Strategy Runtime Caller。
- Runtime Manifest 編排。
- Paper Runtime Candidate 事件鏈。
- Reconciliation 與 flat／cash outcome 等營運狀態處理。
- Paper 主機上的 Linux（amd64 或 arm64）Container 與 Host Broker Gateway 是唯一正式 Runtime 目標。
- 原生告警能力。

這些能力的存在不等於已取得正式 Paper 新風險或 Live 權限。每一個正式 Runtime 路徑仍受 Context、Policy、Release Binding、Operational QA、Risk 與 Broker Gate 約束。

Go Runtime 不負責：

- 自行發明策略。
- 自行改變 Portfolio 決定。
- 覆寫 Risk 拒絕。
- 自行提升策略生命週期。
- 因為 Service 常駐就推定具有 Paper 或 Live 權限。

## 4. Tool Plane：CLI 提供確定性能力

CLI Tool 是 Agent 與 Runtime 共用的受控能力邊界。

主要 Tool：

- `market`
- `strategy`
- `backtest`
- `portfolio`
- `risk`
- `broker`
- `report`
- `memory`
- `ops`

Tool 的責任是依契約執行確定性工作與保存可驗證 Artifact，不是代替 Agent 做投資判斷。

特別邊界：

- Portfolio Tool 不因建立 Proposal 而取得 Portfolio Agent 的最終決策權。
- Strategy Tool 不因產生 Signal 而取得 Risk 或 Execution 授權。
- Risk Tool 的拒絕不可被 Agent、Runtime 或其他 Tool 覆寫。
- Broker Tool 是唯一券商出口。
- 缺少正式 Tool 能力時建立 Tool Gap 或 fail closed，不直接繞過到第三方 API／SDK。

## 5. Operational QA 與 Release Gate

Operational QA 是獨立驗證角色，不屬於 Go Runtime 本身，也不是一般投資 Agent 的替代品。

它負責驗證：

- 正式 Automation／Service／Runtime 身分。
- Release Binding 與 immutable evidence。
- Runtime 寫入、Retry、Watchdog 與事件鏈。
- Alert 與故障路徑。
- 該 Release 實際 Exposure Scope 涉及的日盤、夜盤或跨午夜 E2E。
- Canary／Paper 新風險前的營運 Gate。

Development 或離線測試通過，不代表 `operational_ready`。

## 6. 誰負責什麼

| 能力 | Agent | Go Runtime | CLI Tool |
|---|---|---|---|
| 研究與推理 | 主責 | 不負責 | 提供資料／計算 |
| Strategy Idea | 主責 | 不負責 | 保存／驗證契約 |
| Portfolio 最終判斷 | 主責 | 執行既定結果 | Proposal／驗證能力 |
| 長時間營運 | 不作為主要 Runtime | 主責 | 被呼叫 |
| Cycle / Lease / State | 治理輸入 | 主責 | 支援 |
| Strategy Signal 執行路徑 | 決定允許範圍 | 編排／呼叫 | 確定性 Evaluate |
| Risk | 不可覆寫 | 呼叫並遵守 | Risk Tool 最終 Gate |
| Broker | 不直接繞過 | 呼叫既定路徑 | Broker Tool 唯一出口 |
| Reconciliation | 判讀／升級 | 編排／持續處理 | Broker／Report 等能力 |
| Alert | 判讀／決策 | 觸發／持續監測 | Host 控制面的本機告警紀錄、journal 與 Runtime SQLite 紀錄 |
| Release / QA | 治理與獨立 QA | 被驗證對象 | Evidence／Ops 支援 |

## 7. Agent 工作程序與 Runtime 的關係

互動式開發 Agent 的研究、治理與投資工作程序寫在 `CLAUDE.md` 與 `.claude/`（skills、子 Agent、path-scoped rules）；Paper 主機決策容器的日常盤前選擇依 Release 綁定的 selector 定義（`workspace/automation/selector/paper-selector-2.0.0.json`，prompt 內嵌其中），模型不可用時走程式內明示的 deterministic fallback；`workspace/automation/prompts/` 只剩單日 Trial 線的 prompt。

當工作進入需要持續營運的階段時，不應把程序文件中的每一個步驟解讀為「LLM Agent 必須永遠常駐並逐步執行」。已批准的 Go Runtime 可以承接確定性的持續執行，但不能擴張 Release、Context 或 Policy 所授予的權限。

簡化理解：

```text
Agent 決定「允許做什麼、為什麼做」
              ↓
Go Runtime 保證「持續、按狀態、可恢復地做」
              ↓
CLI Tool 保證「每個外部能力依固定契約做」
              ↓
QA / Release Gate 保證「正式營運前有獨立證據」
```

## 8. Source of Truth

不同問題應讀不同來源：

- 整體責任邊界：本文件。
- 互動式開發 Agent 的行為與工作程序：`CLAUDE.md`、`.claude/skills/`、`.claude/agents/`、`.claude/rules/`。
- Runtime 決策 Agent 的行為：Release 綁定的 selector 定義（`workspace/automation/selector/`）與 `internal/paperday` 的 fallback；Trial 線另見 `workspace/automation/prompts/`。
- Tool 能力與驗證狀態：`tools/REGISTRY.yaml` 與 `tools/*/CLI.md`。
- Go Runtime 實作：當前 Go source、`go.mod`、`cmd/` 與實際 package 結構；主機操作方式見 `docs/operations/paper-host.md`。
- 本次允許範圍：活動 Context／Policy／Decision。
- 正式營運資格：Release Binding、Operational QA 與不可變 Evidence。
- Paper、Risk、Broker、Reconciliation、Review 與 Runtime Event：Go Runtime SQLite；Repository 不保存逐事件鏡像。
- Runtime SQLite 只由該環境的 Runtime 容器開啟；Host、候選與驗收容器讀快照，Dashboard 讀 Paper 容器的讀取 API（`workspace/decisions/2026-10-27-storage-single-owner.md`）。
- 歷史 Release、QA 與 Evidence：Git 歷史或明確外部備份，不是目前狀態。

任何文件與上述動態 Source of Truth 衝突時，不得用 README 或本架構總覽覆寫較具體且經驗證的活動狀態。
