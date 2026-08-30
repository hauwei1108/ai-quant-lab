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
- `research-sample-recency.md` 定義舊資料壓力測試、近期滾動 OOS 與最後未看樣本的分工
- `active-validation-policy.yaml` 指向的活動 Validation Policy
- 實際 Signal、Execution、Holding、Exit Exposure 涉及的資料與策略規格

純日盤歸零策略不需要夜盤 Evidence；跨 Session 持倉策略才需要相應夜盤、跨午夜、跳空、流動性、成本、保證金、監控與退出證據。

## Paper、Risk、Broker 與 Runtime

- 活動 Risk Policy 與 Paper Broker Policy
- `transaction-safety-and-async-governance.md`
- `runtime-cycle-integrity.md`
- `experimental-paper-entry.md` 定義五條安全線及既有固定策略入口
- `experimental-paper-fast-path.md` 定義固定策略與有界 Paper 策略名單的最短流程
- `provisional-paper-admission-1.0.0.yaml` 定義未來暫定 Paper 候選與最多五條名單；目前預設關閉
- `tmf-multi-day-paper-1.0.0.yaml` 定義未來 TMF 多日策略路線；目前預設關閉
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

目前工作樹只保留仍有活動 caller、仍屬安全邊界或作為明確相容性測試 fixture 的規則。歷史版本由 Git 保存，不得被新工作當成活動入口。
