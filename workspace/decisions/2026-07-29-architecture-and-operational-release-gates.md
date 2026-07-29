---
decision_id: architecture-and-operational-release-gates-20260729
created_at: 2026-07-29T16:38:26+08:00
owner: AI Hedge Fund Manager
status: approved
decision_type: governance_and_release_safety
impact_scan_status: completed
unresolved_items: 0
---

# 重大架構確認與營運發佈閘門

## 決定

把最近日夜盤未能完整運行的教訓轉成不可跳過、可由 CLI 與 Audit 驗證的規則：

1. 商品、交易市場、日夜盤、跨 Session、Paper／Live、資金與 Agent 自主權等
   方向性決定，必須先完成基金經理人範圍確認；不得用 Agent 的安全偏好代替人類選擇。
2. 任何可能影響投資營運的 Tool、Workflow、Context、Automation 或 Policy，
   在啟用排程前必須通過版本化情境矩陣及確定性 Operational Preflight。
3. 離線測試通過、設定為 `ACTIVE`、Runtime 真實執行與策略具備 Edge 是四種不同
   證據層級，不得互相冒充。
4. 成功路徑、全現金、缺前置、逾時、控制面不明、中斷恢復、重複觸發、跨午夜、
   強制歸零及機密掃描都屬最低發佈情境。
5. Tool Gap 必須定期用雜湊綁定 Resolution 或明確保留外部阻塞；過期敘述不得作為
   現況報告的唯一來源。
6. 曾在對話、日誌或其他非秘密通道暴露的憑證一律視為可能外洩；只能記錄
   `rotation_confirmed`，不得保存新秘密。

## 人類授權

使用者於本 Session 指示「先做目前能先做的部分」並要求增加避免重犯的規則。
本決定只授權治理、Tool 驗證、離線測試、Tool Gap 整理與版本控制同步；不授權
提高資金、放寬 Risk、建立正式委託、解除 Kill Switch 或啟用 Live。

## 預期成果

- 新增 Architecture Scope 與 Operational Release Gate 鐵律。
- AGENTS、Decision Change、Rules 閱讀順序與 Automation Validation 同步。
- 新增版本化範圍確認與情境矩陣模板。
- Report CLI 提供確定性 `operational-preflight`。
- Audit 驗證 Preflight Artifact 與全部 Evidence SHA-256。
- 補上 Paper Execution 中斷後先 Status／Reconcile、再冪等重播的 E2E。
- 為已完成但缺少正式 Resolution YAML 的兩個研究 Engine Tool Gap 補齊生命週期。
- 建立目前 Release Manifest；離線層通過，但正式控制面尚未驗證時，Paper Runtime
  結論必須維持 `runtime_canary_pending`。

## 不改變

- 日盤與夜盤 Context、策略參數、Portfolio 規則及 Risk 限額。
- 20 萬元 Paper 帳戶、每次最多一口 TMF 與 Live 關閉狀態。
- Broker Tool 唯一出口與 Risk Tool 不可覆寫權限。
- 現有 Automation 排程、模型、推理強度與通知政策。

## 決策影響掃描

- 掃描：`workspace/decisions/2026-07-29-architecture-and-operational-release-gates-impact-scan.yaml`
- 第一次掃描：需要同步規則、AGENTS、Workflow、Report CLI、Registry、模板、
  E2E、Tool Gap Resolution、Run／Handoff／Report、Audit 與 Git。
- 第二次掃描：規則、AGENTS、Workflow、Scope、Report CLI、Registry、E2E、
  Tool Gap生命週期、Run、Manifest、Handoff、Report、Audit及Git同步均已列入
  固定點驗證。
- 未處理項目：0。
