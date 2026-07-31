# 重大架構確認與營運發佈鐵律

## 目的

防止 Agent 在未確認完整營運範圍時自行省略日盤、夜盤、跨 Session、故障恢復或
其他方向性能力，也防止只通過單元測試就把排程視為可營運。

本規則適用於市場、商品、策略、Context、Workflow、Tool、Automation、Risk、
Broker、Paper、Live、通知、資料、模型與成本治理的新增或重大修改。

## 基金經理人範圍確認 Gate

下列任一項會改變平台方向、可交易範圍、資金風險或日常營運方式時，Agent 必須先依
`workflows/governance/architecture-scope-review.md`建立版本化 Scope Artifact，
向 AI Hedge Fund Manager 說明選項、好處、代價與建議，取得明確決定後才可實作：

1. 市場、商品、契約種類與券商。
2. 日盤、夜盤、跨午夜、閉市區間、週末及假日。
3. Paper、Simulation、Live 與首次正式入金。
4. 資金、口數、單筆損失、日損、回撤、保證金及持倉期間。
5. Agent 可自主決定與必須通知／批准的邊界。
6. 策略研究、回測、Validation、Paper 與 Live 生命週期。
7. Market Data、新聞、費率、滑價、交易日曆與資料新鮮度。
8. 下單、取消、停損、強制歸零、對帳、部分成交與中斷恢復。
9. 排程、重試、監控頻率、模型、Token成本與告警管道。
10. 完成定義、驗收週期、可接受的未知事項與停止條件。

不得把使用者未提到某項解讀為不需要；不得用「較安全」作為省略方向確認的理由。
緊急停止新風險、取消、停損、降低部位或 Kill Switch 仍可先執行。

## Session 覆蓋完整性 Gate

Operating Scope 的 `sessions.*: required` 是平台能力與驗收範圍；日盤或夜盤的單一 Context
只能界定那一輪工作，不能把其他 required Session 視為不存在。依
`rules/session-scope-integrity.md`與`workflows/governance/session-coverage-gate.md`，每項
研究、策略資格、Automation 與發佈結論都必須列出 required Session 的覆蓋矩陣。

策略不需要同時交易全部 Session，但它的 `not_applicable` 必須有明確替代路徑，不能讓整個
平台的 Session 被靜默排除。訊號在日盤、執行在夜盤或跨午夜時，資料與測試必須驗證該完整
交集；日盤資料不可替代夜盤 Evidence。

## 營運發佈 Gate

任何可能進入排程、Paper 或 Live 的變更，在啟用前必須：

1. 建立版本化 Operational Preflight Manifest。
2. 使用 `report operational-preflight`驗證所有必需情境、Evidence SHA-256、
   Scope 與權限聲明。
3. 由未參與該Release建置的Operational QA Agent依
   `workflows/governance/operational-qa-release-gate.md`建立事前版本化Test Plan，完成正式
   Automation同身分Runtime Smoke、故障注入、No-Cycle Watchdog、獨立告警及日盤／夜盤／跨午夜E2E。
4. `offline_release_ready`只允許提交程式、規則、Prompt與離線 Artifact；
   不代表 Scheduler、Paper 或 Live 已可靠。
5. QA判定只有`passed`可進入Canary；`failed`或`unknown`都必須停止。互動式Shell、
   離線Replay、設定ACTIVE與Definition雜湊一致均不得替代正式Runtime Smoke。
6. `runtime_canary_pending`只允許未來週期累積 Evidence；不得宣稱營運完成。
7. 只有同一活動契約要求的連續完整市場週期達門檻，且正式控制面為
   `verified_active`，才可得到`operational_ready`。
8. Live 仍需獨立 Live Readiness、費率、策略資格、入金及人類批准；營運
   `operational_ready`不得取代任何 Live Gate。

QA規則生效時，缺少上述事前Test Plan或正式Runtime Smoke的既有Frozen Release不得回填；
建立新Release並重新驗收。

## 最低離線情境矩陣

Manifest 至少必須包含並以真實 Tool 跨層驗證：

- 日盤全現金。
- 日盤一筆完整 Paper 開倉、成交、監控、收盤歸零與對帳。
- 夜盤全現金。
- 夜盤一筆完整 Paper 開倉、成交、監控、04:45準備、04:50主要歸零、04:52一次缺Start重試、
  04:55獨立安全檢查、05:00零曝險、共享帳戶彙總與對帳。
- 缺少 Start 時只取得一次重試。
- 逾時、缺前置與控制面 unknown 時失敗關閉。
- 準時Terminal但Outcome為控制面不明、重大異常、失敗關閉或缺前置時不得計入Canary。
- 交易安全終態不得被Memory、Repository Audit、AI Cost、Research或Live Review阻止或回寫；
  非同步治理失敗只能阻止後續新風險或發佈。
- Automation Gate 缺失、錯週期或錯排程時 Risk 不可覆寫地拒絕。
- 零曝險 stale quote 短路與有曝險 stale quote 阻斷。
- Execution 狀態不明時先 Status／Reconcile，再使用相同 Client Order ID 冪等回放。
- Agent 在 Authorization 或 Submit 後中斷的恢復路徑。
- 重複觸發、強制歸零、跨午夜、休市／換月、Context與Strategy ID一致性。
- 秘密掃描、`.env`禁令與憑證暴露處置狀態。

未支援的部分成交、券商中斷或其他情境只能明確`failed_closed`，不得標示
`not_applicable`來通過發佈。

## 證據分級鐵律

以下四種結論必須分開：

1. `offline_verified`：確定性測試與 Audit 通過。
2. `configuration_verified`：設定檔、Registry 與 SHA-256 一致。
3. `runtime_verified`：正式控制面與真實 Start／Terminal／Readiness 證明已執行。
4. `investment_validated`：策略 Edge、Paper 成交品質及 Live Evidence 充分。

低層證據不得冒充高層證據；任何不確定都必須標記`unknown`。

## Tool Gap 與狀態重整

- 每次重大 Release、Incident Review、Session Checkpoint及對人類回答「還缺什麼」
  前，必須執行`report tool-gaps --status unresolved`。
- 已完成的缺口以`workspace/tool-gaps/resolutions/`雜湊綁定結案，不得修改原文。
- 部分完成但仍未結案的缺口，回報時必須分列已完成與剩餘阻塞；不得照抄過期敘述。
- Tool Gap、Decision、Registry、Workflow互相矛盾時，Release Preflight不得通過。

## 憑證暴露

- 任何曾貼入對話、日誌、Issue、Report或非秘密儲存區的憑證視為可能外洩。
- Agent不得保存、重述或自行旋轉憑證；只可要求人類撤銷並重新產生。
- Repository只可保存`rotation_status: unknown|rotation_confirmed|not_exposed`及確認時間，
  不得保存舊值、新值、帳號或個人資料。
- `rotation_status: unknown`不阻止零資金離線測試，但阻止正式Broker寫入與Live。

## 完成條件

沒有通過 Scope Gate、Operational Preflight、Decision Impact固定點、相關測試、
Audit及Git同步時，不得使用「完整」、「已可靠」、「E2E完成」或「可進Live」。
