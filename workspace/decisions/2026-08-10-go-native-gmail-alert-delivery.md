---
decision_schema_version: 1
decision_id: go-native-gmail-alert-delivery-20260810
created_at: 2026-08-10T10:39:17+08:00
owner: AI Hedge Fund Manager
status: approved_pending_propagation
decision_type: platform_notification_transport
decision_source: 使用者在選擇 Gmail 後明確回覆「批准A方案」
authority_effect: notification_transport_only
investment_decision: false
risk_approval: false
execution_authorization: false
paper_expansion_permitted: false
live_effect: none
---

# Go 原生 Gmail 告警投遞決定

## Fact

- RC2 已完成 Windows Service 零交易 Smoke，但獨立告警投遞尚未取得正式 Delivery Receipt，因此 Paper Canary 維持阻擋。
- 活動 Context 與既有 Workflow 目前把 Gmail Connector 視為外寄者；Codex Connector 不能作為 Go Windows Service 內嵌介面。
- `AIQuantLabRuntime` 使用 `NT AUTHORITY\LocalService`；Windows Credential Manager 的 credential set 依 Windows 身分隔離。
- Gmail API 的 `users.messages.send` 可使用 `gmail.send` scope；Installed App OAuth 可使用 loopback redirect 與 PKCE，並取得離線 refresh token。

## Human Decision

使用者批准方案 A，適用範圍如下：

1. 正式異常告警由 Go Runtime 直接呼叫 Gmail API，不依賴 Codex Agent、Codex Automation 或 Gmail Connector 完成投遞。
2. OAuth token 與收件帳號只保存於 Windows Credential Manager，且必須由正式 Service 身分 `LocalService` 寫入與讀取。
3. Repository、設定、CLI 輸出、Receipt 與日誌不得保存 refresh token、access token、client secret 或實際 Email 地址。
4. 正常作業、投資訊號、帳號資訊與未通過 Report Outbox Gate 的內容仍禁止寄送；只允許去識別異常告警。
5. 這項決定不增加 Paper、Risk、Broker 或 Live 權限；RC3 完成 Operational QA 前 Service 保持 Manual／Stopped，Canary 維持禁止。

## Implementation Choices

| Concern | Selection | Status | Source |
|---|---|---|---|
| Runtime language | Go 1.26.5 | human_confirmed | 使用者先前要求程式統一 Go |
| Delivery provider | Gmail API `users.messages.send` | human_confirmed | 使用者選擇 Gmail 並批准方案 A |
| Credential store | Windows Credential Manager under LocalService | human_confirmed | 方案 A 明示內容 |
| Agent dependency | Formal delivery 不依賴 Agent／Connector | human_confirmed | 方案 A 取捨 |
| OAuth flow | Desktop installed-app loopback redirect with PKCE | implementation_detail | 不改變已批准 Provider、身分、Credential Store 或權限 |
| OAuth scopes | `gmail.send openid email` | implementation_detail | 寄信及解析本人收件別名所需最小集合 |
| Bootstrap | Service 身分持有 PKCE verifier、接收 loopback callback 並寫入自己的 Credential Manager | implementation_detail | 避免跨 Windows 身分傳遞 token |
| Recipient representation | Repository 只保存 `fund_manager` alias；實際地址只存在 Credential Manager | existing_contract_only | 維持既有去識別通知契約 |
| Receipt | Runtime SQLite append-only delivery event；`report alert-receipt` 只讀查詢 | existing_contract_only | 維持去識別、包含 Gmail message/thread hash 與 deduplication key 的回執語意 |

## Alternatives Considered

- Codex Gmail Connector：設定較簡單，但正式送達依賴 Task host、Connector 掛載與 Agent；未選用為正式 Runtime Adapter。
- SMTP App Password：需要長期密碼且權限較粗；未選用。
- 變更 Service 身分為互動使用者：會擴大既有 LocalService 身分決定；未選用。
- Machine-scope plaintext／`.env`／Repository token：禁止。

## Release Boundary

- 新 Release：`go-paper-runtime-rc-20260810-3`。
- RC2 保持 Frozen 歷史狀態，不回填新通知能力。
- RC3 必須重新建立 Release Manifest、Preflight、Frozen QA Plan、同身分 Gmail Bootstrap／Delivery Smoke、故障注入與獨立 QA。
- 本 Decision 在 Context、Workflow、Registry、Runtime、Receipt 與 QA 全部同步前維持 `approved_pending_propagation`。

## Offline Propagation (2026-08-11)

- Alert queue、deduplication、delivery outcome 與 receipt 的唯一正式資料源是 Go Runtime SQLite；目前工作樹不建立逐封 JSON Outbox、Receipt 或獨立 dedup database/file。
- `report alert` 只驗證 Incident／活動 Context／證據並冪等寫入 SQLite；預設資料庫為 `workspace/runtime/ai-quant-lab.sqlite3`，可用明確 `--db` 覆寫。
- `report alert-receipt` 只接受 `--alert-id` 與可選 `--db`，只能查詢 Runtime 自動寫入的狀態，不能輸入 Provider ID 或人工建立回執。
- Runtime 對 provider 已接受但結果不明的事件寫入 `unknown` 並禁止自動重送；只有明確未被 provider 接受的 `failed` 事件可重試。
- 本輪只移除 Python `report alert`／`alert-receipt` 路徑及被 Go＋SQLite 取代的 legacy alert outbox／receipt／dedup 實作；其他 Python Report 命令保留。
- 本輪僅為離線程式改造與目標測試；不建立／輪替／撤銷 OAuth secret，不啟動 Service、Paper 或 Live。
