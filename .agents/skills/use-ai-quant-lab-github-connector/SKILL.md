---
name: use-ai-quant-lab-github-connector
description: 正確掛載、發現、驗證並使用 AI Quant Lab 的 GitHub Connector，處理 Repository、Issue、Comment、Label、PR 與 QA Finding 同步。當使用者提到 @GitHub、GitHub Connector、Issue 數量、Issue 查詢或更新、既有 Issue 去重、QA Issue 建立／留言／狀態核對，或 Agent 必須判斷 GitHub Plugin 已安裝但本輪 Connector 是否真正可呼叫時使用。
---

# AI Quant Lab GitHub Connector

## 核心鐵律

把下列四層分開判斷，不得互相冒充：

1. GitHub Plugin／Skill 已安裝。
2. 本輪已附加 `@GitHub` App。
3. 本輪工具清單實際存在可呼叫的 GitHub Connector 方法。
4. Connector 呼叫已成功通過身分、Repository 與權限驗證。

Plugin 檔案存在只證明安裝完成；先前回合曾成功只證明當時可用；本機 `git push` 成功只證明
Git remote 憑證可用。三者都不能單獨證明本輪 GitHub Connector 已掛載或已授權。

不得把「本輪未掛載」說成「Connector 不可用」，也不得把空的 MCP resources/templates 單獨當成
Connector 故障證據；Issue Connector 可能以 Tool 而非 Resource 形式提供。

## 必要工作流程

### 1. 解析專案與授權

- 先完整遵守 Repository 根目錄 `AGENTS.md`、活動 Context、政策與 GitHub Issue 治理規則。
- AI Quant Lab 預設 Repository 為 `hauwei1108/ai-quant-lab`；仍應用本機 remote 或使用者提供的 URL
  驗證，不得僅憑記憶操作。
- 若 `github:github` Skill 可用，先完整讀取並依其 connector-first 流程工作。
- 將「查詢」與「外部寫入」分開；Issue 建立、留言、編輯、標籤、關閉或 PR 操作不得超出使用者
  明確要求及既有治理授權。

### 2. 每輪重新發現 Connector

在任何 Browser、`gh` 或「不可用」結論前，完成以下發現：

1. 搜尋本輪直接暴露及 deferred tool inventory 中名稱或描述含 `github`、`repository`、`issue`、
   `comment`、`pull request` 的方法。
2. 若環境提供 MCP server discovery，再核對 GitHub server；資源為空不能單獨推導 Tool 不存在。
3. 找到 Connector 方法後，先做最小唯讀呼叫：取得目標 Repository 或既有 Issue。
4. 依實際結果分類，不得用猜測補值：
   - `connector_callable`：方法存在且唯讀呼叫成功。
   - `connector_not_mounted_current_turn`：Plugin／Skill 存在，但直接與 deferred inventory 都沒有
     GitHub 方法，且 MCP server discovery 也無對應 server。
   - `connector_auth_failed`：方法存在，但回傳登入或授權錯誤。
   - `connector_permission_denied`：已登入，但目標 Repository／操作權限不足。
   - `connector_target_not_found`：Connector 可用，但 Repository、Issue 或 PR 不存在。

只有後四種的實際證據可支持阻塞說明。不得因名稱不熟悉、只查一次、或只看 Skill 清單就停止。

### 3. 正確理解 `@GitHub`

- 將 Connector 掛載視為本輪／本 Task 的能力狀態；每輪都重新發現，不假設先前掛載永久延續。
- Prompt 中一般文字「GitHub」或 Plugin Skill 自動觸發，不等於 Composer 已附加
  `[@github](plugin://github@openai-curated-remote)` App。
- 如果 Connector 專屬工作確實因 `connector_not_mounted_current_turn` 阻塞，先用盡現有 Connector
  discovery、已驗證的 `gh`、正式 API／CLI 與登入瀏覽器能力。只有結果無法安全完成時，才精確說明
  唯一人類步驟是重新附加 `@GitHub`；不得要求使用者代貼留言、代跑命令或代操作 Issue。

### 4. Connector-first 操作

1. 用 Connector 讀取目標 Issue／PR 與目前狀態。
2. 建立 Issue 前先以根因、標題與本地 Issue Record 去重；禁止因 Connector 重試另開重複 Issue。
3. 更新既有 Finding 時，留言到原 Issue；除非治理規則要求且使用者已授權，不得改標題或另開單。
4. 寫入前在 commentary 明確重述 Repository、Issue 編號及動作；不得重述秘密或受保護原文。
5. 寫入後重新讀取目標，取得 Connector 回傳或頁面上的 comment／issue 識別、時間與 URL 作為收據。
6. 沒有可驗證收據時只能標記 `unknown` 或 `pending_external_sync`，不得宣稱已同步。

## AI Quant Lab Issue 安全邊界

- QA 的 `failed`、blocking `unknown` 或可驗證 Incident 必須去重後建立或更新 GitHub Issue。
- Owner Agent 可修復與留言，但不得自行關閉 Issue、選擇 QA 結果或宣告 Release 放行。
- 關閉 P0／P1 Finding 必須符合既有治理規則、獨立 Operational QA 與 Release Manager 驗收；使用者單純
  要求「更新」不等於授權「關閉」。
- Issue 建立或留言不代表修復、commit、push、Release QA、Runtime QA、Audit 或
  `operational_ready` 已完成。
- 不得把 `.env`、秘密、憑證、Capability Token、Claim Token、帳號、收件地址或原始隔離 Trace
  寫入 GitHub。
- 對 quarantine、unsafe、raw token、non-qualifying 或明確禁止讀取的 Evidence，只能引用已核准的
  safe index、去識別摘要、雜湊、commit SHA 與安全 Artifact 路徑；不得為了 Issue 內容讀取原文。
- Frozen／retired Release 不得因 Issue 更新而原地修改或恢復權限。

## 本地同步與收據

GitHub 寫入成功後才更新本地 Issue Record。至少保存：

- Repository 與 Issue／PR 編號。
- 外部物件 URL 或 Connector 識別。
- 動作種類與 Connector 回傳狀態。
- 去識別時間、相關安全 Evidence SHA-256 與 commit SHA。
- `issue_closed`、`release_effect`、`authority_effect` 等不得誤解的狀態欄位。

本地 Record 或決策因此變動時，執行 Decision Impact Scan 至 `unresolved_items: 0`，完成範圍化測試、
秘密掃描、commit、push，以及本機／追蹤分支／`git ls-remote` SHA 核對。

## 失敗與備援

- Connector Tool 存在但呼叫失敗：保留原始錯誤類別，先判斷 auth、permission、target 或暫時性錯誤；
  不得立刻改稱「Connector 不存在」。
- `gh` 與本機 Git 是獨立權限鏈；只有 `gh auth status` 與實際 Issue API 成功能證明 `gh` 可作備援。
- Browser 只能在 Connector 與正式 CLI／API 都無法完成時使用；先讀取 Browser Skill，遵守外部寫入的
  action-time confirmation，並把收據標成 Browser，不得冒充 Connector receipt。
- 使用者明確要求 Connector 時，不得靜默改用 Browser。
- 所有外部同步失敗都不得擴張 Automation、Risk、Broker、Canary、Paper 新風險或 Live 權限。

## 最小完成標準

只有同時滿足以下條件才可宣稱 GitHub 工作完成：

1. 目標 Repository 與 Issue／PR 已由 Connector 讀取確認。
2. 要求的外部動作已成功，且沒有建立非預期重複物件。
3. 寫入後已重讀並取得可驗證收據。
4. 若有本地變更，已完成治理重掃與範圍化 commit／push／遠端 SHA 核對。
5. 未關閉未經授權的 Issue，未改變 Release 或交易權限，未暴露秘密或受保護 Evidence。

