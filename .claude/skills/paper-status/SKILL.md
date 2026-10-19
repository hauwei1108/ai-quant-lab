---
name: paper-status
description: 唯讀檢查 AWS 與 Paper Runtime：身分、主 Stack、CloudWatch Alarm、Host Broker、Container、Paper timers 與服務結果。問 AWS、雲端、Runtime、Paper 或服務是否正常時使用；不部署、不改狀態。
model: sonnet
effort: medium
context: fork
allowed-tools:
  - Bash(python -I -B .claude/skills/triage-alert/scripts/taipei_now.py)
  - Bash(aws --profile ai-quant-lab-codex-development --region ap-east-2 sts get-caller-identity *)
  - Bash(aws --profile ai-quant-lab-codex-development --region ap-east-2 cloudformation describe-stacks *)
  - Bash(aws --profile ai-quant-lab-codex-development --region ap-east-2 cloudwatch describe-alarms *)
  - Bash(aws --profile ai-quant-lab-codex-development --region ap-east-2 ecr describe-images *)
  - Bash(gh auth status)
  - Bash(gh workflow run cloud-operations.yml --repo hauwei1108/ai-quant-lab --ref main -f action=status)
  - Bash(gh workflow run cloud-operations.yml --repo hauwei1108/ai-quant-lab --ref main -f action=agent-paper-status)
  - Bash(gh workflow run cloud-operations.yml --repo hauwei1108/ai-quant-lab --ref main -f action=agent-paper-timeline -f relative_path=*)
  - Bash(gh run list *)
  - Bash(gh run view *)
  - Bash(gh run watch *)
---

# Paper 狀態檢查

任務：以唯讀方式取得同一時間點的 AWS 基礎設施與 Paper Runtime 狀態，先給結論再列欄位。本次關注重點：$ARGUMENTS（空白時做完整檢查）。

## 邊界

- 用 Bash 工具執行下列命令，形式照抄。不 dispatch 其他 `cloud-operations` action，不呼叫 SSM `SendCommand`／`StartSession`，不讀 Secret 值，不改 IAM，不建 change set，不部署，不碰 Recovery Gate，不啟停 Paper／Live，不呼叫 Broker／Risk／Execution。
- frontmatter 的 `allowed-tools` 只是預先核准下列命令，不限制其他工具。唯讀靠本節邊界，以及 guard 與 settings 的 deny／ask 規則，不靠這份清單。
- AWS 只用 profile `ai-quant-lab-codex-development` 與 Region `ap-east-2`。profile 失敗時回報精確 blocker，不換其他 profile、不要求 Owner 登入；Runtime 的 `status` workflow 仍可獨立嘗試。
- 每個 action 每次檢查最多 dispatch 一個新 run。找不到新 run 時，先查同一時間窗內的既有 run，不重送。
- 發現正在發生的交易安全事件（委託或部位狀態不明、該歸零未歸零、對帳失敗、Live 不是 stopped）時，停止其餘檢查並立即回報，讓主對話依 `triage-alert` 處理。

## 1. 查核時間

執行 `python -I -B .claude/skills/triage-alert/scripts/taipei_now.py`，輸出的時間記為 `analysis_as_of`。重點涉及 Alarm、Incident、Email 或事件先後時，讀 `.claude/skills/triage-alert/SKILL.md`，依其時間序列分類；來源時間、時區或先後無法驗證的結論標 `UNKNOWN`，不把預定執行當成已啟動。

## 2. 基礎設施

1. `aws --profile ai-quant-lab-codex-development --region ap-east-2 sts get-caller-identity --output json`：Account 必須是 `681311246911`，Arn 必須是 `arn:aws:iam::681311246911:user/ai-quant-lab-codex-development`。不符時停止 AWS 這條鏈並回報。
2. `aws --profile ai-quant-lab-codex-development --region ap-east-2 cloudformation describe-stacks --stack-name ai-quant-lab --output json`：`StackStatus`、最近更新時間與 Outputs。不查詢或修改開發用憑證的 Access Stack。
3. `aws --profile ai-quant-lab-codex-development --region ap-east-2 cloudwatch describe-alarms --alarm-name-prefix ai-quant-lab --output json`：逐一保留 `StateValue`、`StateReason`、`StateUpdatedTimestamp`。沒有結果不等於正常，標 `UNKNOWN`。
4. 只有重點包含 Image 或發布狀態時，才執行 `aws --profile ai-quant-lab-codex-development --region ap-east-2 ecr describe-images --repository-name ai-quant-lab-runtime --image-ids imageDigest=<sha256:...> --output json`，看 exact digest 與 scan 狀態。不 pull、push、scan 或刪除 Image。

## 3. Runtime

Host Broker、Container、Paper timers 與服務狀態只從 `cloud-operations.yml` 取得：

1. `gh auth status` 確認 CLI 可用。
2. 記下 dispatch 前的時間，再執行：
   - `gh workflow run cloud-operations.yml --repo hauwei1108/ai-quant-lab --ref main -f action=status`
   - 需要 Paper 當日狀態時：`gh workflow run cloud-operations.yml --repo hauwei1108/ai-quant-lab --ref main -f action=agent-paper-status`
   - 需要某交易日事件時：`gh workflow run cloud-operations.yml --repo hauwei1108/ai-quant-lab --ref main -f action=agent-paper-timeline -f relative_path=YYYY-MM-DD`，依輸出的 `next_offset` 用 `YYYY-MM-DD/OFFSET` 續讀到 null；`event_count` 是全日事件數，單頁不能代表整日。`/signal` 可唯讀讀取原始訊號；不用 `/report`（它會查券商並寫入 SQLite）。
3. 用 `gh run list --repo hauwei1108/ai-quant-lab --workflow cloud-operations.yml --event workflow_dispatch --json databaseId,url,headSha,createdAt,status,conclusion` 找出 dispatch 時間之後唯一的新 run，保存 run ID、URL、`headSha`、`createdAt`、`status`、`conclusion`。無法唯一辨認時標 `UNKNOWN`，不重送。
4. 用 `gh run watch <id> --repo hauwei1108/ai-quant-lab` 等到結束，再用 `gh run view <id> --repo hauwei1108/ai-quant-lab --log` 讀完整 log。Workflow 失敗時仍讀可用輸出與失敗階段，不把 `failed` 說成沒有狀態。
5. 從 status 輸出擷取：
   - Host Broker active／inactive、local socket、exact digest。
   - Paper／Live／Development Container 的 running／stopped／absent 與 health。Live 必須是 stopped。
   - 活動 Release 完整交易 timer set 中每個 timer 的 load、enabled／disabled、active／inactive、`safe_paused`。
   - `aiql-agent-paper-decision-premarket`、`aiql-agent-paper-decision-intraday`、`aiql-agent-paper-session`、`aiql-agent-paper-failure-safety`、`aiql-agent-paper-eod`（Portfolio 則是其 tick、安全、EOD 與 review service）的最後 result、exit status 與進出時間。
   - Recovery Gate 或讀取失敗訊號。

只有完整 timer set 全部 `disabled` 且 `inactive` 才稱為安全暫停；缺失、混用、命令失敗或時間無法驗證一律 `UNKNOWN`。timer 狀態不代表 Paper／Live 已獲批准。

## 判讀

- `healthy`：來源呼叫成功，狀態明確符合現行 Runtime 契約，相關 Alarm 為 `OK`。
- `degraded`：來源可驗證，但至少一項是 failed、unhealthy、應 active 卻 inactive、Alarm 或 Recovery Gate 異常。
- `UNKNOWN`：來源、時間、身分、run receipt、欄位或先後無法驗證。
- `not_observed`：本次沒有查的層，例如未問到的 Image，或尚未到時間的交易時段。

主 Stack `*_COMPLETE` 不代表 Runtime healthy；Workflow 成功不代表投資、Paper 或 Live 正常。旁支缺陷只回報，不修。

## 回報

第一句是整體結論，再列：

- `analysis_as_of`
- AWS identity 與主 Stack
- Host Broker
- Paper／Live／Development
- Paper timers 與主要 services
- CloudWatch Alarms
- Workflow run URL、SHA、conclusion
- 已驗證的異常、`UNKNOWN`、`not_observed` 與各自的實際影響
- `transaction_authority`／`live_effect`：本次 Evidence 能驗證才填值，否則 `UNKNOWN`

回報不含 Access Key、Secret、帳號或收件資訊、未去識別的原始 Evidence 或逐筆 Runtime log。狀態檢查不建立 Repository 檔案，也不為單次觀察 commit 或 push。
