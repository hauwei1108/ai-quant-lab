---
name: check-ai-quant-lab-aws-status
description: 檢查並整合 AI Quant Lab 的 AWS 身分、CloudFormation、CloudWatch、Host Broker、Runtime Container、Paper timers 與服務健康狀態。使用者要求檢查 AWS、雲端、Runtime、Alarm、服務是否正常或目前運作狀態時使用；只讀取與回報，不部署、不復原、不啟用 Paper／Live。
---

# Check AI Quant Lab AWS Status

以正式控制面取得同一時間點的 AWS 基礎設施與 Runtime 狀態，明確區分已驗證、異常與
`UNKNOWN`。例行檢查不得要求 Owner 做 SSO。

## 先讀取

- Repository 根目錄 `AGENTS.md`
- `.agents/skills/deploy-ai-quant-lab-cloud-runtime/SKILL.md`
- `docs/operations/aws-cloud-runtime.md`
- `.github/workflows/cloud-operations.yml`

若使用者提到 Alarm、Incident、Email、異常先後或排程狀態，再讀取
`workflows/governance/alert-triage.md`，並完整遵守其時間序列分類。

若本輪要使用或確認 GitHub Connector，再讀取
`.agents/skills/use-ai-quant-lab-github-connector/SKILL.md`。

## 安全邊界

- 本 Skill 只允許唯讀 AWS API 與正式 `cloud-operations.yml` 的 `action=status`。
- 不得 dispatch 其他 action，不得直接呼叫 SSM `SendCommand`／`StartSession`，不得讀取 Secret
  值、修改 IAM、建立 change set、部署、清除 Recovery Gate、啟用或停用 Paper／Live、呼叫
  Broker／Risk／Execution 或送委託。
- 不得為例行狀態檢查改用管理員 SSO。專用 profile 失敗時回報精確 blocker；Runtime status
  Workflow 仍可獨立嘗試。
- 一次狀態要求最多 dispatch 一個新 `status` run。找不到新 run 時先查詢同一時間窗內的既有
  run，不得盲目重送。

## 建立查核時間

先取得目前 `Asia/Taipei` 時間並記為 `analysis_as_of`。若來源時間、時區或事件先後無法驗證，
相關結論標記 `UNKNOWN`；不得自行補造時間或把預定執行冒充已啟動。

## 基礎設施狀態

使用 profile `ai-quant-lab-codex-development` 與 Region `ap-east-2`：

1. 執行 `aws sts get-caller-identity`，確認 Account 為 `681311246911`、Arn 為
   `arn:aws:iam::681311246911:user/ai-quant-lab-codex-development`。不符時停止該權限鏈並回報。
2. 以 `cloudformation describe-stacks` 查詢主 Stack `ai-quant-lab` 的 `StackStatus`、最近更新時間與
   Outputs；不得查詢或修改專用 Access Stack。
3. 以 `cloudwatch describe-alarms` 查詢 `ai-quant-lab` Alarm，逐一保留 `StateValue`、
   `StateReason` 與 `StateUpdatedTimestamp`。沒有結果不等於正常，標記 `UNKNOWN`。
4. 只有使用者詢問 Image／發布狀態時，才以 ECR 唯讀命令查 exact digest 與 scan status；不得 pull、
   push、scan 或刪除 Image。

## Runtime 狀態

Runtime、Host Broker、Paper timers 與服務狀態只透過 `.github/workflows/cloud-operations.yml` 的
`action=status` 取得：

1. 驗證 Repository 為 `hauwei1108/ai-quant-lab`、ref 為 `main`。
2. 若本輪有可呼叫且支援 GitHub Actions 的 Connector，優先使用並保存 run receipt；否則先以
   `gh auth status` 驗證 CLI，再執行：

   ```powershell
   gh workflow run cloud-operations.yml --repo hauwei1108/ai-quant-lab --ref main -f action=status
   ```

3. 記錄 dispatch 前時間，從該時間之後的 `workflow_dispatch` runs 找出唯一新 run，保存 run ID、
   URL、`headSha`、`createdAt`、`status` 與 `conclusion`。若無法唯一辨認，標記 `UNKNOWN`，不得重送。
4. 等待該 run 結束並讀取完整 job log。Workflow 失敗時仍讀取可用輸出與失敗階段，不得把
   `failed` 說成無狀態。
5. 從固定 status output 擷取：
   - Host Broker active／inactive、local socket、exact digest。
   - Paper／Live／Development Container running／stopped／absent 與 health；第一階段正常 Live 必須是 stopped。
   - 每個 Agent Paper timer 的 load、enabled／disabled、active／inactive、`safe_paused`。
   - Codex decision、session、failure-safety 與 eod service 的最後 result、exit status 與進出時間。
   - Recovery Gate 或讀取失敗訊號。

只有 timer 同時為 `disabled` 與 `inactive` 才能稱為安全暫停；缺失、命令失敗或時間不可驗證一律
為 `UNKNOWN`。不要從 timer 狀態推定 Paper／Live 已獲批准。

## 判讀

- `healthy`：來源呼叫成功，狀態明確符合現行 Runtime 契約，且相關 Alarm 為 `OK`。
- `degraded`：來源可驗證但至少一項為 failed、unhealthy、inactive（應 active 時）、Alarm 或
  Recovery Gate 異常。
- `UNKNOWN`：來源、時間、身分、run receipt、欄位或先後無法驗證。

不要因單一 Stack `*_COMPLETE` 就宣稱 Runtime healthy，也不要因 Workflow 成功就宣稱投資、Paper
或 Live 正常。旁支缺陷只回報，不自行修復；正在發生的交易安全事件則依 `AGENTS.md` 先做既有
授權範圍內的降風險動作。

## 回報

先給整體結論，再用精簡欄位回報：

- `analysis_as_of`
- AWS identity 與主 Stack
- Host Broker
- Paper／Live／Development
- Paper timers 與主要 services
- CloudWatch Alarms
- Workflow run URL、SHA、conclusion
- 已驗證異常、`UNKNOWN` 與其實際影響
- `transaction_authority`／`live_effect`：只有本次 Evidence 可驗證時填值，否則為 `UNKNOWN`

回報不得包含 Access Key、Secret、帳號收件資訊、原始未去識別 Evidence 或逐次 Runtime log。狀態
檢查不建立 Repository artifact，也不因單次 observation commit／push。
