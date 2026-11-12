---
decision_schema_version: 1
decision_id: paper-stage-agent-authority-20261112
date: 2026-11-12
owner: Repository Owner
status: proposed
decision_source: On 2026-11-12 the Owner wrote in the project thread "還有AWS這也是一直卡到MCP或是權限問題 在dry run 我認為這些都是期待你有最高權限去處理", answered the eight-item decision page at 15:08 Taipei with "我的決定：1A 2A 3A 4A 5A 6A 7A 8A", and at 16:53 chose "照做" on the card "照這份第一批方案與決定書內容開始做嗎？" for workspace/plans/2026-11-12-batch1-stop-self-locking.md, whose section "授權決定書的內容" lists what this file has to say. This file takes effect only when the Owner confirms its text in the thread; the confirmation is recorded under 狀態.
supersedes_in_part:
  - items 4, 6, 7 and 8 of agent-host-commands-20261028
  - items 3 and 5 of agent-host-deploy-20261029
  - items 2, 3 and 6 of agent-host-max-allowlist-20261030
  - item 4 of github-host-command-20261106
  - the first bullet of "明確不包含" in agent-merges-own-pr-20261111
authority_effect: paper_stage_agent_host_actions_and_flat_lock_behavior_only
investment_decision: false
risk_approval: false
execution_authorization: false
live_effect: none
---

# Paper 階段的授權：Agent 可以自己做的主機動作、空手不上鎖、收盤後換版

Paper 跑了 11 個交易日出了 30 件事故，沒有一件下錯單或虧錢。多數是空手的模擬帳戶被自己的安全機制鎖住，或換版出錯之後要等 Owner 逐次點頭才能收尾（`workspace/plans/2026-11-12-batch1-stop-self-locking.md`）。Owner 決定在 Paper 階段把例行的主機動作交給 Agent，自己只留 Live、秘密、上限與帶著部位時的解鎖。

## 適用範圍

- 只適用 Paper 階段：Live 關閉、券商是永豐模擬環境的期間。開 Live 之前要重新檢討這份決定，把放寬的地方補回去；沒有重新檢討並經 Owner 確認，不得沿用到 Live。
- 只談 Paper 主機。研究機與 crypto-quant-lab 的主機照各自的決定。
- 本檔沒有點名修改的舊決定照舊有效。

## Owner 決定（2026-11-12）

### 一、Agent 可以自己做、事後用一行回報

條件一律以當下重新查到的 `status` 與 `recovery-status` 為準，不用記憶、先前的輸出或別人轉述的狀態。任何一項條件不成立或看不清楚，就不適用，先問 Owner。

1. **查狀態、看紀錄。** `status`、`recovery-status`、`timeline`、`logs`、`dashboard-read`，以及之後加進指令單的讀 journal 動作。

2. **解鎖並重開排程。** 清除鎖（Recovery Gate）用 `complete-recovery`。重開排程只重開主機現行的那一版，不換版：用 `portfolio-recover`（先 verify 再 resume）；它進指令單之前，用 `migrate-daily <現行 release>/paused-repair-<當日>` 或 `paused-night-repair-<交易日>`。下列條件全部成立才做：
   - 帳戶 0 口，當日與多日兩格都是 0。
   - 0 掛單。
   - 沒有狀態不明的委託或進場指令。
   - 對帳成功。
   - 沒有做到一半的換版或修復；有的話先照第 4 項收尾。
   - 不是 Owner 自己停的。Owner 在主機下的，或 Owner 要 Agent 下的 `deactivate`、`safe-close`、`stop paper` 所留下的鎖與暫停，要 Owner 說可以才解。查不出鎖是怎麼來的，也先問。

   回報寫明是哪個鎖、為什麼鎖、解鎖當下的狀態與結果。

3. **換版。** 包含建置、`import-release`、`prepare-daily`、`migrate-daily`、`release`、`install-control`、`upgrade-paired`。下列條件全部成立才做：
   - 內容已經合併進 `main`。屬於大變更的（`CLAUDE.md`「工作方式」），它的方案 Owner 已經核准。
   - 與變更相稱的測試在 session 內跑過；碰到 Risk、Broker、Execution 或 Paper 控制的，`safety-reviewer` 已通過。
   - 交易日台北時間 13:50 之後才開始。
   - 一個台北日期只換一次。當天換版失敗、已回到原版，當天不再試，隔天再換。
   - 換版過程中，主機用新版重跑當天 08:15 的盤前判斷並通過；不通過就由主機回到原版。主機這一次沒有做這個重跑時（例如時間已晚，改做別種演練），不算符合。
   - 主機程式自己的換版前檢查全部通過。不用停 Paper、上鎖或 `paused-*` 的切換去跳過其中任何一項。

   其他情況的換版（盤中的緊急修正、同一天第二次、需要跳過重跑）照舊先問 Owner，只執行 Owner 核准的那一次。回報寫明換上哪一版、結果、有沒有回到原版；帶著留倉部位換版時，另外寫明換版前後的部位一致。

4. **換版失敗的收尾。** 終態不明時，用原本那一次的請求或映像收尾：`upgrade-paired-recover`，以及進指令單之後的 `recover-release <原本那次的 exact image>`。不重送、不換目標。收尾的結果是暫停，之後能不能重開排程看第 2 項。部位、掛單或委託狀態不明時不適用：只做 Status 與 Reconcile，並問 Owner。

5. **清硬碟。** 只刪舊的 Runtime 與 Dashboard 映像、舊的建版目錄與匯入暫存檔，保留現行、前一版與等待中的那一版。只經指令單的固定動作做；這個動作寫好並進指令單之後才適用。不碰 SQLite Evidence、Context、設定與秘密。

6. **重啟 Paper 程式與主機上連永豐的程式。** 用 `heal`：以同一個 exact image 重啟，有鎖時不重啟 Paper。`start` 仍是 Owner 專屬。

7. **更新指令單。** 指令單是 AWS 上的 SSM Document `ai-quant-lab-agent-paper-ops`，它決定 Agent 能在主機上做哪些動作。下列條件全部成立才做：
   - 指令單能放哪些動作仍由 Owner 決定。這次核准加的是四個：`recover-release`、`portfolio-recover`、清硬碟、讀 journal。要再加別的動作或放寬參數，先另提方案給 Owner 核准。
   - 範本的修改已經合併進 `main`，更新用的就是 `main` 上那一份。
   - 這次更新只改到指令單這一個資源。會動到主機、IAM、網路或其他資源，就停下來問 Owner。
   - 被對話的自動安全審核擋下時不繞過，改請 Owner 在 AWS 主控台按一次。

### 二、仍然只有 Owner 能做

- 開 Live、第一次 Live、入金，以及 `stage-live`。
- 放或換任何秘密：永豐憑證、LINE token、FinMind 與其他金鑰。`refresh-secrets`、`install-host-broker`、`bootstrap*`、`validate-shioaji`、`run-host-tool`、`start`、`switch-paper`，以及任何讀 `/etc/aiql/secrets` 或 `/run/aiql-secrets` 的方式，照舊永不進指令單。
- 提高資金、口數或 Risk 上限，換券商，改市場或商品範圍，改排程的時間或頻率。
- 帶著部位、有掛單或有狀態不明的委託時的解鎖與重開排程。Agent 可以先查清楚並說明狀況，但每一次都要 Owner 當下同意。這類情況，以及對帳失敗、Risk 或 Live 邊界異常，都屬於 `CLAUDE.md` 說的重大異常，重啟要 Owner 明確批准；第一節第 2 項的空手鎖不算。
- 建立或修改 IAM 角色與權限邊界，建立新的 AWS 資源。

### 三、仍然先問 Owner

- 補進場（`replay-entry`）與計畫性的停 Paper（`stop paper`）：只在 Owner 於對話中點名該次之後做。
- 不符合第一節條件的換版、解鎖與收尾。

降低風險的動作照舊不用等，事後回報：`deactivate`、`safe-close`、`stop live`、`recovery-order`。

### 四、不開放

- 在主機上執行指令單以外的任何指令，包括 Session Manager 與 `AWS-RunShellScript`。

### 五、兩條新的系統規則

這兩條改的是主機程式的行為。各自的程式 PR 合併、測試與 `safety-reviewer` 通過、換版上線之後才生效；在那之前主機照現在的行為。

1. **空手時查不到永豐，不上鎖。**
   - 「空手」是三件事同時成立：帳本 0 口、沒有等待中的委託、上一次成功讀到永豐時是 0 口 0 掛單。
   - 空手時讀不到永豐，所有時間點都只記一則警示、跳過那一步、下一次再試，不上鎖也不提早收盤。進場那一分鐘讀不到，就是當天不進場。空手時的例行查詢改成 15 分鐘一次。
   - 只有逾時與斷線算「查不到」。認證失敗或資料異常照舊算失敗。
   - 只要有一次讀成功卻發現部位、掛單或委託對不上，照舊上鎖。
   - 沒有讀到最新的帳戶狀態，絕不送新單。

2. **空手的自動鎖，主機自己解。**
   - 每次上鎖都寫下原因、時間、哪一步、當時有沒有部位、是自動還是手動。
   - 主機每 5 分鐘檢查一次。鎖是自動產生的、帳戶空手、沒有掛單、沒有狀態不明的委託或進場指令、沒有做到一半的換版或修復，而且對帳成功，就自動解鎖並重開排程，同時發出警示。
   - 一個台北日期最多 3 次，超過就停下來等人。08:46 到 08:48、14:59 到 15:01 不動作。
   - 絕不自動解：Owner 手動停的、有部位或掛單、委託或進場指令狀態不明、換版或修復做到一半、沒有寫明原因的舊鎖。
   - Owner 要它停手，照舊下停止指令即可：手動下的鎖不會被自動解。

### 六、換版規矩

1. 只在交易日收盤後（13:50 之後）換。
2. 一天一版。
3. 不用停 Paper 當作換版的手段。
4. 第 2 批（用真實一天的重播當換版門檻、錄永豐的真實回應、一個指令換版）驗收之前，不加新策略、不改策略參數。這延長了 `workspace/plans/2026-11-09-strategy-plugin-and-logging.md` 的「做 A、B 期間不加新策略」。
5. 同一份方案的 B3（策略引擎整理）往後排。

## 取代與修訂的舊規定

舊決定的檔案不改寫，以下列對照為準。

- `2026-10-28-agent-host-commands.md`
  - 第 4 項（換版類指令只執行 Owner 已核准的那次換版）：改為第一節第 3 項。符合條件時 Agent 自己做並事後回報；不符合時照舊只執行 Owner 核准的那一次。
  - 第 6 項（`complete-recovery` 的條件）：併入第一節第 2 項，多一個條件（不是 Owner 自己停的），並加上重開排程。
  - 第 7 項「永不進白名單」：拿掉 `portfolio-recover` 與 `recover-release` 兩個，其餘照舊。
  - 第 8 項「Stack 更新由 Owner 在 CloudFormation 主控台執行」：只更新指令單的那一種改為第一節第 7 項，其他 stack 更新照舊由 Owner 做。
- `2026-10-29-agent-host-deploy.md`
  - 第 3 項（`install-control`、`upgrade-paired` 只執行 Owner 核准的那一次換版）：改為第一節第 3 項。
  - 第 5 項裡 Stack 更新由 Owner 執行的部分：只更新指令單的那一種改為第一節第 7 項。
- `2026-10-30-agent-host-max-allowlist.md`
  - 第 2 項（永不進白名單的清單）：同樣拿掉 `portfolio-recover` 與 `recover-release`，其餘照舊。
  - 第 3 項裡「和換版一樣」所指的換版核准：改為第一節第 3 項。`replay-entry` 與 `stop paper` 要 Owner 點名該次，不變。
  - 第 6 項（CloudFormation stack 更新等 AWS 層的寫入仍由 Owner 執行，理由是「讓 Agent 能更新 stack 就等於能自己改白名單」）：只更新指令單的那一種改為第一節第 7 項，其他照舊。該項擔心的事由第 7 項第一點處理：指令單能放哪些動作仍由 Owner 決定。
- `2026-11-06-github-host-command.md`
  - 第 4 項裡 `prepare-daily`、`migrate-daily`、`release` 仍要 Owner 對該次動作核准的部分：改為第一節第 3 項。`portfolio-recover` 不在任何 Document 內的部分：改為可以加進指令單。`replay-entry`、`stop paper`、`stage-live`、秘密與 `bootstrap*` 不變。
- `2026-11-11-agent-merges-own-pr.md`
  - 「明確不包含」第一點「換版、`replay-entry`、停 Paper 仍要 Owner 對該次動作的同意；解 Recovery Gate 要 Owner 當下同意」：換版與解鎖改照第一節第 2、3 項，`replay-entry` 與停 Paper 不變。合併 PR 本身仍然不是換版許可，換版要符合第 3 項的每一個條件。
- `2026-10-27-aws-paper-host.md` 第 5 項（D3）「AWS 資源由 Owner 在 CloudFormation 主控台建立」：不變，只有第一節第 7 項的指令單更新例外。
- Owner 2026-11-05 在對話說的「不能擅自關安全鎖」：縮小為「符合第一節第 2 項條件的空手鎖 Agent 可以解，符合第五節第 2 條的由主機自動解；其餘的鎖仍要 Owner 當下同意，並說明是哪個鎖、為什麼鎖」。

## 不變的底線

`CLAUDE.md`「交易安全」全部照舊：Risk 拒絕不可覆寫；Broker Tool 是唯一券商出口；委託狀態不明時只做 Status 與 Reconcile，不重送；Live 關閉；不讀、不輸出、不記錄秘密；被拒時改走安全路徑，不找繞道。

本決定只改「要不要先問 Owner」，不放寬主機程式任何一個動作原有的檢查。第一批第 1、2 步對「必須完全空手」的修改，依已核准的方案另走各自的 PR。`.claude/hooks/guard.py`、`.claude/settings.json` 與 IAM 邊界不在本變更內。

## 影響檢查

1. 權限、資金與 Live 邊界：Live 與入金不變；資金、口數與 Risk 上限不變；策略名單與 Context 不變。改變的只有 Paper 主機動作「要不要先問」的界線。
2. Risk、Broker、Execution、Reconciliation：本變更不改任何程式。第五節兩條規則的程式另走 PR，各自附測試與 `safety-reviewer`。
3. Context、Policy、Strategy、CLI Contract：不變。指令單要加的四個動作另走 PR，加進去之前照舊。
4. 部署、排程、回滾與測試：換版多了時間與次數的限制（收盤後、一天一次）。排程的時間與頻率不變；空手時查永豐的間隔改 15 分鐘屬於第五節第 1 條。回滾見下。
5. 秘密、通知與資料安全：秘密的規則不變。LINE 通知是通知政策的改變，在第一批第 6 步另附決定，取代 `2026-10-27-aws-paper-host.md` 第 6 項（D4）的「不推播」。

## 明確不包含

- 開 Live、提高任何上限、改策略名單或 Context。
- LINE 通知（第一批第 6 步另附決定）與 Paper 改本機模擬成交（第 4 批）。
- `guard.py`、`.claude/settings.json`、IAM 邊界與 GitHub 通道角色的任何修改。
- 指令單內容的實際修改：四個動作的程式與範本另走 PR。
- 研究機與 crypto-quant-lab 的主機。

## 和 Owner 看過的方案文字不同的地方

方案的「授權決定書的內容」一節是 Owner 2026-11-12 16:53 同意的。寫成正式文字時多了下面五點。前四點是把條件寫得更細或更緊，沒有多開放任何動作；第 5 點是把一句過時的話改成和 11/11 的決定一致。

1. 第一節第 2 項多一個條件：不是 Owner 自己停的。
2. 第一節第 3 項把「一天一版」寫成一個台北日期只換一次、失敗當天不再試，並寫明不符合條件時照舊先問。
3. 第一節第 7 項多一個限制：指令單能放哪些動作仍由 Owner 決定，這次只核准四個。
4. 取代清單多列四處說同一件事的舊文字：`2026-10-28` 第 6 項、`2026-10-29` 第 3 項與第 5 項、`2026-11-06` 第 4 項。
5. `.claude/rules/deploy-ci.md` 原本寫只部署「`main` 上 CI 全綠的精確 commit」。照 `2026-11-11-agent-merges-own-pr.md` 第 3 項（測試在 session 內跑，不等 GitHub Actions），改成已合併進 `main`、測試在 session 內跑過的精確 commit。

## Rollback

Owner 說一句即可收回第一到四節與第六節：另立一份決定寫明恢復先問，把本檔 `status` 改為 `superseded`，並把同一變更改過的規則文字改回。第五節的兩條規則上線之後要收回，換回前一版程式。

## 狀態

- 2026-11-12：`proposed`。本檔的文字等 Owner 在對話確認。確認之前，換版與解鎖照舊先問 Owner。
- 第一節第 1 項的讀 journal、第 2 項的 `portfolio-recover`、第 4 項的 `recover-release` 與第 5 項，要等指令單更新之後才用得到。
- 第五節的兩條規則要等第一批第 3、4 步上線。
