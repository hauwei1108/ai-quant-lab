---
name: investment-task
description: 投資作業：市場狀態判斷、Portfolio 或 cash 方案、Risk 結果、交易日檢討、組織記憶召回，以及任何涉及 Task Context、Paper 或 Live 部位判斷的請求時使用。策略研究、回測與 Qualification 改用 strategy-research；Paper 切換、暫停與恢復改用 paper-ops。
effort: high
---

# 投資作業

Paper 的每日選擇、委託、停損與歸零由 Paper 主機上已批准的 Runtime 程式執行（`docs/operations/local-paper-host.md`）。本 skill 處理互動式的投資判斷與檢討；這裡的結論不會成為 Paper 的決策輸入，要改變 Paper 必須經 `paper-ops` 與新的 Release。

## 分流

- 策略想法、回測、驗證、Qualification：`strategy-research`；獨立驗證交給 `strategy-validator` 子 Agent。
- Paper 切換、暫停、恢復與 Release：`paper-ops`。Paper 主機現況：`paper-status`。告警與事件先後：`triage-alert`。
- 修改平台、Tool、Runtime、治理或排程：`plan-change`。
- Live 準備度只由 Owner 以 `/live-readiness` 執行。

## 開始前

1. **Task Context。** 找出本次明確的 Context（Owner 指定，或任務指名的 `workspace/context/` 檔案），核對 `mode`、`status`、版本、商品、Session 與限額。已完成、其他任務或只存在 Git 歷史中的 Context 都不能用（Context 原則見 `CLAUDE.md`）。
2. **沒有可驗證的 Context 時 fail closed。** 只回報唯讀 CLI 或已記錄證據中的事實；不做 Regime 判斷、Portfolio 方案或 Risk 評估，也不建立 artifact。說明缺少哪個 Context；需要新 Context 時走 `plan-change`。
3. 市場、模式、商品、策略與限額只來自本次任務與 Context，不從環境變數、記憶或過去對話取得。
4. 只讀本次直接相關的規則：Context 本身、活動 Investment Mandate（`workspace/context/` 中的 `investment-mandate-*.yaml`）、`rules/strategy-lifecycle.md`、Context 指定的 `rules/market-regime/` 規格，以及所用 CLI 的 `CLI.md`。不預載整個 `rules/` 或歷史 Evidence。Mandate 通知政策裡 `Codex` 一詞的對照見 `.claude/rules/tools-cli.md`「通知」。
5. 只驗證本次實際的 Signal、Execution、Holding 與 Exit Exposure；本次沒有的 Session 能力不阻擋工作。

## Tool

- 只透過 `tools/REGISTRY.yaml` 登錄的 CLI 取得外部能力：`market`、`strategy`、`backtest`、`portfolio`、`risk`、`broker`（唯讀查詢）、`report`、`memory`、`ops`（狀態查詢）。參數、Exit Code 與副作用依各自的 `CLI.md`。
- CLI 缺少必要能力或執行失敗：在 `workspace/tool-gaps/` 依 `workspace/templates/tool-gap.md` 記錄 Tool Gap，停止該步驟與其下游。不得改用第三方 API、SDK、資料庫或臨時腳本補洞。
- CLI 提供資料、計算、驗證、Risk 與 Broker 能力；投資判斷由角色做出。CLI 執行成功不等於任何核准。

## 角色硬限制

各角色的細節見 [references/roles.md](references/roles.md)。

- Research 與 Backtest 不交易。
- Portfolio 只提出方案，不呼叫交易型 Broker 命令，不覆寫 Risk。
- 委託只由 Go Runtime 依精確綁定且未過期的 Risk Authorization 執行。互動式 session 不送單，也不產生 Execution Authorization。

## 工作內容

- 市場狀態：[references/market.md](references/market.md)
- Portfolio、cash、Risk 評估與 Research 模式演練：[references/portfolio.md](references/portfolio.md)
- 組織記憶的召回與教訓：[references/memory.md](references/memory.md)
- 交易日檢討：見下一節。

例行的 Market Regime、Idea 淘汰、cash、Portfolio 與檢討結論，寫在各自的 domain artifact 或直接回報；只有 `rules/decision-change-control.md` 列出的變更才建立重大 Decision。角色之間用簡短訊息或既有 artifact 交接，只有重大跨角色風險、Incident 或正式 Release 才建立 Repository Handoff。

Agent 撰寫的 artifact 使用繁體中文，包含唯一識別碼、建立時間與資料截止時間、所用 Tool 與參數摘要、結論、證據、風險與信心。不得包含 API Key、Token、帳號，或券商回應中的個人識別資料。

## 交易日檢討

1. 證據以 Paper 主機的 append-only SQLite 為準，經 `paper-status` 請 Owner 取得；有平日 07:45 的 `aiql-daily-review` 覆盤時先讀它。以被檢討交易日實際綁定的 Release 與 Context 為準；本機 `workspace/` 的執行產物不是 Paper 證據。
2. 分開評估投資結果、策略品質、執行品質與流程遵循；Tool Gap、資料問題與違規分開列出。
3. 單日盈虧不能判定策略或 Agent 有效；它只是 Observation，不得直接成為規則。
4. 實際 Exposure 涉及夜盤時，分開檢查日盤訊號、夜盤成交、跨午夜的交易日映射、Context 規定的歸零時點與零部位、短方子樣本及共用帳戶損益；不得與日盤週期混成一筆證據。
5. 尚未退出的持倉結果標 `not_observed`；證據不足標 `UNKNOWN`，不補寫推測。
6. 檢討是交易安全終態之後的非同步工作，不得回寫或否定已完成歸零與對帳的交易終態（非同步治理的語意見 `.claude/rules/paper-runtime.md`）。
7. 需要改 Policy、策略階段、資金或 Risk 上限的改善，整理成待 Owner 決定的事項；可研究的題目交給 `strategy-research`。只有已完成對帳且當次證據已驗證的週期，才可交給組織記憶。

## 停止條件

- Risk Tool 拒絕（只移除該提案）。
- 必要的 CLI 不存在或失敗。
- 資料過期、不完整或時間戳不明；尚無完整交易時段或遇休市時改為等待。
- Context、模式、策略版本、Authorization 或 Broker 狀態不一致。
- 持倉、成交與帳務無法 Reconcile。
- 要求 Live、入金、提高硬上限或重大異常後恢復，但沒有 Owner 批准。
- 指令可能揭露秘密，或會使用已暴露的憑證。

停止只停新風險與下游步驟；取消、停損、Risk Exit、降低部位、強制歸零與 Reconcile 不受影響。停止後不得用臨時程式或第三方 API 繞過。

## 回報

持有現金與正常的研究失敗都是有效結果，不需要額外的治理 artifact。
