# 規則層

規則只定義不可繞過的安全與可信度要求。Agent 依任務風險讀取相關規則，不需要每次讀取整個 `rules/`。

## 所有任務

- `core-principles.md`
- `authority.md`
- `security.md`
- `tool-boundaries.md`
- 本次 Task Context 與直接相關的 CLI 契約

## 研究、回測與策略 Qualification

- `strategy-lifecycle.md`
- `active-validation-policy.yaml` 指向的活動 Validation Policy
- 實際 Signal、Execution、Holding、Exit Exposure 涉及的資料與策略規格

純日盤歸零策略不需要夜盤 Evidence；跨 Session 持倉策略才需要相應夜盤、跨午夜、跳空、流動性、成本、保證金、監控與退出證據。

## Paper、Risk、Broker 與 Runtime

- 活動 Risk Policy 與 Paper Broker Policy
- `transaction-safety-and-async-governance.md`
- `runtime-cycle-integrity.md`
- 適用的 Operational Release 與 QA 規則

## 平台開發

- `platform-development-verification-stages.md`
- 重大方向變更時才讀取 `human-decision-and-implementation-choice.md`與`decision-change-control.md`
- 只有會產生交易副作用或正式部署時，才讀取 Operational Release 規則

## 優先序

1. Risk、Broker、Secret、交易安全與 Live 不可覆寫規則
2. 使用者本次明確指示
3. 通過驗證的 Task Context、Policy 與 Strategy Version
4. 直接相關 Workflow
5. Agent 與 Skill 的預設作法

歷史 Policy、Context、Decision、Plan、Handoff 與 Evidence 保留供稽核，不代表仍然生效，也不屬於每次任務的必讀介面。

## Legacy 相容檔

下列檔案只為既有Release的路徑／SHA驗證保留，不再是活動治理入口，也不得被新工作引用：

- `rules/session-scope-integrity.md`
- `workflows/governance/decision-impact-scan.md`
- `workflows/governance/session-coverage-gate.md`
- `workflows/governance/version-control-sync.md`
- `rules/operational-qa-issue-lifecycle-1.0.0.md`
- `rules/qa-issue-routing-1.0.0.yaml`
- `workspace/templates/decision-impact-scan.yaml`
- `workspace/templates/platform-parent-report.yaml`
- `workspace/templates/platform-execution-handoff.md`
- `workspace/templates/qa-github-issue-record.yaml`
- `agents/governance-release-manager/AGENT.md`
