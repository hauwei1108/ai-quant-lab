---
decision_schema_version: 1
decision_id: agent-dashboard-read-20261029
date: 2026-10-29
owner: Repository Owner
status: approved_for_agent_host_commands
decision_source: On 2026-10-29 the Owner said in the project thread "我覺得你需要有個方式能讓你自己verify你做的" (21:51 Taipei), picked "兩個都做" on the decision card for a read-only dashboard-read host command (21:53 Taipei) and merged PR #187, which carried the plan workspace/plans/2026-10-29-agent-dashboard-read.md (22:23 Taipei).
supersedes_in_part: agent-host-commands-20261028
authority_effect: no_change_to_paper_or_live_authority
investment_decision: false
risk_approval: false
execution_authorization: false
live_effect: none
---

# Agent 以 `dashboard-read` 讀 Paper 主機的 Dashboard 資料

## Owner 決定（2026-10-29）

1. `workspace/decisions/2026-10-28-agent-host-commands.md` 第 2 項白名單的「查詢與研究」類加入 `dashboard-read <路徑>`。其他各項不變；第 7 項「永不進白名單」清單不變。
2. `dashboard-read` 只對 Paper container 的 Dashboard read API socket（主機 `/srv/aiql/paper/read-api/dashboard.sock`）發一個 GET。路徑與查詢參數只限 `internal/papercontrol/dashboard_read.go` 列出的 9 個路徑和各自的鍵，值只含 `[A-Za-z0-9_.-]`。其他一律 `argument_invalid`，而且不會連線。
3. read API 沒有寫入路徑，也不持有秘密，所以這個指令不給 Agent 任何寫入、下單、Risk、Broker 或 Live 能力，也不需要 Google 登入。
4. 讀到的資料只用來驗證數字和本機重播截圖，存在 Agent 的暫存目錄。這些資料不進 Repo，也不放專案檔案（Runtime Evidence 不進 Repo）。

## 用法

- 參數格式為 `<路徑>:鍵=值:鍵=值`，因為 SSM 的 `argument` 不允許 `?` 和 `&`。例：`/history/trades:range=all:limit=100`、`/history/day:trading_date=2026-10-30`。
- 回應超過 20,000 位元組時，先回 `{"status":"parts","parts":N,"sha256":…}`。Agent 再以 `:part=0` … `:part=N-1` 逐段讀取（base64），接起來後核對 sha256。不一致代表讀取途中資料變了，要整份重讀。
- 本機重播：每個路徑存一個檔，例如 `/history/trades` 存成 `history_trades.json`（可以是 body，也可以是整個指令結果）。接著執行 `node scripts/dashboard.mjs screenshot <out> --replay <dir>`，每份資料都會先通過頁面的合約檢查才供應給頁面（`frontend/preview/replay.ts`）。

## 效果

- 主機上的 `aiql-agent-paper` 多一個只讀子指令，SSM Document 的 `allowedValues` 多一項。IAM 邊界不變。
- 生效需要 Owner 在 CloudFormation 更新 stack `ai-quant-lab-paper-host`，主機不會重開。另外要裝含這個子指令的控制包（Agent 經既有的 `build-release`／`install-control`）。

## 已知風險

- 結果會留在 Systems Manager → Run Command 紀錄。內容是 Paper 模擬帳戶的部位、損益與日誌，沒有秘密或券商帳號。
- read API 的記憶體和併發上限（192 MiB、同時兩個投影）由 Agent 與 Dashboard 共用。它的 `oom_score_adj` 是 1000，不會擠掉交易程序。

## 狀態

- 2026-10-29：方案核准。
- 2026-10-30 01:31（台北）：主機生效。Agent 經 Document 實際執行 `dashboard-read`，`/status` 回 `Success`；`/history/strategies`、`/history/performance`、`/history/trades`、`/portfolio/positions` 與分段（`part`、sha256）都取回，本機重播截圖與主機資料一致（完成條件 1–3 observed）。
