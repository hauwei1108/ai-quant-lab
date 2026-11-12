---
name: strategy-research
description: 台指期策略研究、回測與驗證：新構想轉成可否證假設、本機探索回測與淘汰、Development 凍結重跑、研究漏斗上限、Shadow 前瞻觀察、試驗紀錄，以及交給 strategy-validator 的獨立驗證。研究、回測、驗證策略或評估新 Idea 時使用。
effort: high
---

# 策略研究

把市場現象變成可否證、可重現的策略證據，或明確淘汰它。研究與回測只產生證據：不交易、不呼叫 Risk 或 Broker Tool，也不授予任何 Strategy 升級、Qualification、Signal、Paper、Risk、Broker 或 Live 權限。

## 開工前

- 先讀 `rules/research-sample-recency.md`、`rules/strategy-lifecycle.md` 與 `workspace/research/current-focus.md`（目前主線與停止條件）。已被既有結果淘汰的相同假說不重跑。
- 沒有本次明確建立且通過驗證的 Research Context 時只可規劃：不得 `strategy register` 正式 Candidate，也不得執行研究週期的投資流程（Context 原則見 `CLAUDE.md`）。
- 只用 `tools/REGISTRY.yaml` 登錄的 CLI，實作狀態以 REGISTRY 為準；契約見 `tools/backtest/CLI.md`、`tools/strategy/CLI.md`、`tools/market/CLI.md`、`tools/memory/CLI.md`。不以 Notebook、臨時腳本或文字推測取代正式 CLI 結果。
- 新策略沒有已登錄 Engine，或 CLI 缺少必要能力時，在 `workspace/tool-gaps/` 依 `workspace/templates/tool-gap.md` 記錄 Tool Gap 並停止該 Candidate。

## 升級邊界

本段是這條規則的唯一位置，其他檔案只放指標。

- 本機可以用不含秘密、不需帳戶能力的歷史資料快速回測，只供探索與淘汰。本機結果不得授予 Strategy 升級、Qualification、Signal、Paper、Risk、Broker 或 Live 權限。
- 準備進入正式 Strategy Library 或 Experimental Paper 的候選，必須以完全相同的凍結資料契約、參數、成本與樣本切分在 Paper 主機的 Development 環境重跑。只有 Development 結果可以作為正式 Qualification Evidence。
- 重跑由 Agent 經指令單以 `run-tool <請求>` 執行（指令單不可用時，Agent 寫出精確請求，由 Owner 在主機以 `aiql-agent-paper run-tool <請求>` 執行）。Artifact 以同一途徑執行 `backtest export` 取回，並核對原始檔 SHA-256。
- 本機探索的 Run 明細與研究中間稿不是正式紀錄，不逐檔提交。試驗紀錄見 [references/trials.md](references/trials.md)。

## 流程

先凍結，後看結果。同一個 session 可以寫假設也可以跑回測，但回測前必須已凍結並保存假設、參數空間與樣本切分。不得用自己的回測批准自己的 Idea；正式驗證交給獨立的 `strategy-validator`。

1. **事前去重**：看本週期任何新結果前，以研究選擇前的時間執行 `memory index` 與 `memory recall`，用 `strategy list` 保存 Library Snapshot，必要時用 `backtest trial-history` 查同家族試驗。檢查相似假設、拒絕原因、資料重用與既有 Tool Gap，保存 Recall Artifact。Recall 不是績效 Evidence；不得把後來的結果帶回事前假設、角色、參數或 Candidate 排名。
2. **可否證假設**：
   - 事前指定角色 `return_seeking`、`regime_specialist` 或 `hedge`，看結果後不得更改。
   - 寫明經濟或行為理由、進出場概念、商品、頻率、成本與可能的失效原因。用 Market CLI 取得可驗證資料，不以單一近期圖形提出策略。
   - 指定版本化 Regime 規格，事前聲明適用與禁止 Regime、訊號衝突時的結果、Regime 改變時的退出規則、最低信心與現金退路。
   - 定義有限參數空間，不得先看回測再補寫理由。沒有可否證性的題目可以拒絕；不得把 Idea 標記為可交易。
   - 記錄實際 Signal、Execution、Holding、Exit 的 Exposure Scope。策略只驗證它實際會進入的 Session，不要求它證明保證不會進入的 Session；平台宣稱的日盤、夜盤與跨午夜能力在平台 Operational Release 驗證，不得反向阻塞沒有該 Exposure 的策略。
3. **樣本分工**：看結果前依 `rules/research-sample-recency.md` 固定舊資料壓力用途、近期時間序 OOS 窗口與最後未看樣本。
4. **Coverage 與登錄**：對事前選定方向建立 Schema v5 Candidate 草稿（格式 `workspace/templates/candidate.md`）與固定 Config，用 `backtest coverage` 檢查；它只計數，沒有績效也沒有訊號。達標才把雜湊綁定 Evidence 寫入 `research_coverage`，再以 `strategy register` 登錄為 `idea`；未達標不登錄。純日盤歸零策略用完整日盤 Coverage；夜盤或跨 Session 策略才需要同一契約、交易日映射與執行價格交集。週期上限與分支見 [references/funnel.md](references/funnel.md)。
5. **回測**：正式 Backtest 或一次探索損益，兩者事前分流，見 [references/backtest.md](references/backtest.md)。
6. **結果分流**：淘汰並保存理由；探索結果只做分類；值得升級者走 Development 重跑；正式 Backtest 證據交給驗證。
7. **獨立驗證**：正式 Validation、Strategy Qualification 或判斷證據是否足夠時，啟動 `strategy-validator` 子 Agent，只交給它 Candidate、凍結 Plan、Run 證據與驗收問題。判定規則見 [references/validation.md](references/validation.md)。
8. **紀錄**：研究週期的全部 Idea、未選原因、Coverage、Run、Validation、Tool Gap 與資料重用揭露寫入 `workspace/research/cycles/` 下的該週期目錄；試驗身分見 [references/trials.md](references/trials.md)。

前瞻 Shadow 觀察只在明確開啟時使用，見 [references/shadow.md](references/shadow.md)。

## 生命週期

各階段的進出條件以 `rules/strategy-lifecycle.md` 為準：

```text
idea → backtested → experimental_paper → validated_candidate → live_eligible → live → suspended／retired
```

該檔尚未列出 `provisional_paper`。這條旁路依 `tools/strategy/CLI.md` 與 `tools/REGISTRY.yaml`：未啟用的 `idea` 或 `backtested` 經 `ops provisional-paper assess` 與 `strategy admit-provisional` 進入，上限一口、預定損失 4,000 元。凍結重跑的證據檔寫 `environment: development`，准入以 `development_evidence_reference` 指向它；`baseline` 與 `stress` 各記 `run_id`、`artifact_sha256`，以及 Owner 在主機執行 `aiql-agent-paper run-tool` 的結果 `run_status: completed` 與 `exit_code: 0`（Runtime 的准入檢查只接受這組欄位；2026-10-22 前的 `aws_development` 證據保留自己的 `ssm_status`／`ssm_response_code`）。它不是正式 Qualification，也不啟用 Paper timers、Risk、Broker 或 Live。實際進入 Paper 由 `paper-ops` skill 處理。

## 停止與長批次

- 不為找到正結果無限探索，也不為配額硬湊 Idea 或 Candidate；0 個是正常結果。沒有新樣本可驗證時，結論是等待或淘汰。
- 需要與原假說不同的規則或持有時間，就是新研究；Fingerprint 與舊家族揭露依 `rules/research-sample-recency.md`「Coverage 與淘汰語意」。
- 長批次（多月資料、批次回測）用 `/goal` 寫出可檢查的終態與事先約定的停止條件，持續到達成；一個批次完成只是進度。回合上限只是寫在條件裡、由評估模型判斷的一句話，不是強制上限。
