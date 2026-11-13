# .claude/skills 來源與修改紀錄

本目錄有兩類 skill：本專案自有的 skill，以及從 [mattpocock/skills](https://github.com/mattpocock/skills) 選擇性引用的工程 skill。設計理由見 `workspace/decisions/2026-10-18-claude-code-harness.md`。

## 專案自有

| Skill | 觸發 | 用途 | 來源 |
|---|---|---|---|
| `investment-task` | 模型自動 | 投資、市場、Portfolio、Risk 與交易日檢討；Task Context 與角色邊界 | 新建 |
| `strategy-research` | 模型自動 | 策略假設、回測、驗證與研究批次 | 新建 |
| `plan-change` | 模型自動 | 新需求或範圍變更的方案、能力盤點、估工與 Owner 提問 | 新建 |
| `paper-ops` | 模型自動 | Paper 策略切換、計畫性暫停與恢復、Release 分流、完成欄位 | 新建 |
| `triage-alert` | 模型自動 | 告警與 Incident 的台北時間、事件先後與交易安全影響 | 新建，附 `taipei_now.py` |
| `paper-status` | 模型自動 | 唯讀判讀Paper 主機狀態（經指令單執行唯讀動作，不可用時請 Owner 執行並貼回） | 由 `check-ai-quant-lab-aws-status` 改名 |
| `deploy` | Owner `/deploy` | 建置、發布、失敗回復與排程變更（`references/schedules.md`） | 由 `deploy-ai-quant-lab-cloud-runtime` 改名 |
| `live-readiness` | Owner `/live-readiness` | 第一次 Live 建議的證據判定 | 新建 |

## 外部工程 Skills：Matt Pocock

- Repository：`https://github.com/mattpocock/skills`
- 固定 ref：`main`
- 來源 commit：`2ab958093e83e0ec752e6c1c5932da465bf23e0c`
- 授權：MIT，詳見 `LICENSE-mattpocock-skills.txt`
- 更新方式：手動重新審查、重新安裝並更新本檔；不接受背景自動更新

### 已引用

| Skill | 觸發 | 用途 | 本地修改 |
|---|---|---|---|
| `tdd` | 模型自動 | 以 public interface 與已確認 seam 驅動 red-green-refactor | 有 |
| `diagnosing-bugs` | 模型自動 | 建立可重現、可判定的診斷迴圈，再做假設、修復與回歸驗證 | 無 |
| `codebase-design` | 模型自動 | 以 module、interface、seam、adapter、depth、locality 建立共享設計語言 | 無 |
| `standards-spec-review` | Owner 指令 | 將 Standards 與 Spec 兩條審查軸分開 | 有，由上游 `code-review` 改名 |
| `domain-modeling` | Owner 指令 | 維護 `CONTEXT.md` 名詞表並記錄架構決定 | 有 |
| `improve-codebase-architecture` | Owner 指令 | 以報告與對話找出架構深化機會 | 有 |
| `writing-great-skills` | Owner 指令 | 編寫與審查可預期、可組合的 Skill | 無 |

### 不重新引入

上游 `grill-me` 依賴不存在的 `/grilling`，`to-spec`、`to-tickets` 需要上游 setup 且產出本 Repository 不保存的規格與 ticket，`implement` 會自動 commit；第三方 UI skill `frontend-ui`、`shadcn`、`ui-styling` 針對 Tailwind／shadcn／Next.js，`shadcn` 還會執行未鎖版本的 `npx`。對應工作由 `plan-change`、`implementer` 子 Agent 與 `.claude/rules/frontend.md` 承接。

### 本地修改

- `standards-spec-review/SKILL.md`（上游 `code-review`）：改名，讓內建的 `/code-review` 與 `/security-review` 恢復可用；加上 `disable-model-invocation: true`；Spec 來源改為 Owner 核准的計畫、`workspace/decisions/` 與 commit 中的 GitHub issue／PR；Standards 來源改為 `CLAUDE.md`、符合變更路徑的 `.claude/rules/` 與 `tools/*/CLI.md`；註明安全路徑仍要 `safety-reviewer`。
- `domain-modeling/SKILL.md`：加上 `disable-model-invocation: true`；改為單一 context 的實際目錄（根目錄 `CONTEXT.md` 與 `workspace/decisions/`）；`ADR-FORMAT.md` 改名為 `DECISION-FORMAT.md`，改用 `YYYY-MM-DD-<slug>.md` 命名、繁體中文，並指向 `rules/decision-change-control.md`。
- `improve-codebase-architecture/SKILL.md` 與 `HTML-REPORT.md`：不存在的 `/grilling` 改為 `plan-change`；ADR 改為 `workspace/decisions/`；`domain-modeling` 改為直接讀檔（它不能被其他 skill 呼叫）。
- `tdd/SKILL.md`：第 36 行的 `code-review` 改為 `standards-spec-review` 或內建 `/code-review`。

## AI Quant Lab 適配規則

1. `CLAUDE.md`、`.claude/rules/`、專案自有 skill 與 `workspace/context/` 優先於上游 skill 的內容。
2. 上游 skill 只補強平台工程品質，不賦予投資判斷、風控、券商、Paper／Live 或排程權限。
3. 投資作業用 `investment-task`；TDD、除錯或 review 流程不能繞過 CLI、Risk Tool、Broker Tool、Release 檢查或 fail-closed 條件。
4. 上游要求 issue tracker、`docs/adr/` 或其他上游目錄時，對應到本 Repository：規格來自核准的計畫與 `workspace/decisions/`，名詞在 `CONTEXT.md`。不執行上游 setup。
5. `diagnosing-bugs` 的測試、trace、fixture 或 instrumentation 遵守本專案的秘密、外部介面與版本控制規則，不直接呼叫第三方 API 繞過正式 CLI。
6. `writing-great-skills` 只改善 Skill 的可預期性與可組合性，不改變安全、權限、風控、Broker、Paper／Live 或 Release 的語意。

## 完整性與 SHA-256

本目錄下的上游檔案是可編輯的 repository-owned copy。下列雜湊是來源 commit 的上游 `SKILL.md`，以 Git 儲存的 LF 內容計算（例如 `git show HEAD:<path> | sha256sum`）。`.gitattributes` 讓 `.claude/skills/**` 在每個平台都以 LF checkout，所以工作樹檔案也可直接計算。表中標「有」本地修改的檔案，目前內容與雜湊不同是預期的，差異見「本地修改」。更新上游時重新審查差異，並更新來源 commit 與本節。

```text
a8d50abac5a4018f60e1d911d4b6f4e36454ca14d6c390c0695a578c7de65dad  codebase-design/SKILL.md
6a65cc61114f96db07ec41e3920e67c9c5bf70dd6e0901eb9460ebcb2bdc209f  code-review/SKILL.md（本地為 standards-spec-review/SKILL.md）
7a0779480f323a66d109404646bcc1a14bf0232b45b3e3ea93b652a035718acb  diagnosing-bugs/SKILL.md
152e2c97239affb12a60c5f4a7e74ab546a49ae169688c81f4e2ccc42dafa579  domain-modeling/SKILL.md
4b4cb798c3863d5b6f5c0b4604af1ecb5beb6df82553c972898a91ba38bcf289  improve-codebase-architecture/SKILL.md
5363bb2775679fe9311fbb67947f95359169c6e7f1fac77c0f25e190bca6cf2f  tdd/SKILL.md
4d6ccbc3760b1bd4107c495a79872286ea69494003f3b0a719fc95b147457061  writing-great-skills/SKILL.md
```
