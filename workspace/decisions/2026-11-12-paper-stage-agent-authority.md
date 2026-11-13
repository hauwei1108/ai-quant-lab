---
decision_schema_version: 1
decision_id: paper-stage-agent-authority-20261112
date: 2026-11-12
owner: Repository Owner
status: approved
decision_source: On 2026-11-12 the Owner wrote in the project thread "還有AWS這也是一直卡到MCP或是權限問題 在dry run 我認為這些都是期待你有最高權限去處理", answered the eight-item decision page at 15:08 Taipei with "我的決定：1A 2A 3A 4A 5A 6A 7A 8A", and at 16:53 chose "照做" on the card "照這份第一批方案與決定書內容開始做嗎？" for workspace/plans/2026-11-12-batch1-stop-self-locking.md, whose section "授權決定書的內容" lists what this file has to say. The Owner confirmed this file's text on 2026-11-13 at 09:23 Taipei by choosing "確認" on the decision card "確認這份授權決定書的文字嗎?", whose other options were "確認,但換版前仍等 CI" and "先不確認,我要改"; the confirmed text is the content of commit f9b7eed, and the confirmation is recorded under 狀態.
supersedes_in_part:
  - items 4, 6, 7 and 8 of agent-host-commands-20261028
  - items 3 and 5 of agent-host-deploy-20261029
  - paper-migration-window-removed-20261029 (the program keeps no time window; the Agent's own switches default to after 13:50 on a trading day, once a day)
  - items 2, 3 and 6 of agent-host-max-allowlist-20261030
  - item 4 of github-host-command-20261106
  - the first bullet of "明確不包含" in agent-merges-own-pr-20261111
  - item 5 (D3) of aws-paper-host-20261027, only for stack updates that change nothing but the command document
authority_effect: paper_stage_agent_host_actions_and_flat_lock_behavior_only
investment_decision: false
risk_approval: false
execution_authorization: false
live_effect: none
---

# Paper 階段的授權：Agent 可以自己做的主機動作、空手不上鎖、收盤後換版

Paper 跑了 11 個交易日出了 30 件事故，其中 9 件是空手的模擬帳戶查不到永豐而提早收盤或上鎖，13 件和換版有關（`workspace/plans/2026-11-12-batch1-stop-self-locking.md`）。出事之後還要等 Owner 逐次點頭才能收尾。Owner 決定在 Paper 階段把例行的主機動作交給 Agent，自己只留 Live、秘密、上限、帶著部位時的解鎖，以及重大異常之後的重啟。

## 適用範圍

- 只適用 Paper 階段：Live 關閉、券商是永豐模擬環境的期間。開 Live 之前要重新檢討這份決定，把放寬的地方補回去；沒有重新檢討並經 Owner 確認，不得沿用到 Live。
- 只談 Paper 主機。研究機與 crypto-quant-lab 的主機照各自的決定。
- 本檔沒有點名修改的舊決定照舊有效。

## Owner 決定（2026-11-12）

### 一、Agent 可以自己做、事後用一行回報

每一項的條件全部成立才做。任何一項不成立或看不清楚，就不適用，先問 Owner。判斷的依據：

- 部位、兩格帳本、掛單、狀態不明的委託與進場指令、鎖、排程與 Live 的狀態，看當下重新查到的 `status`，不用記憶、先前的輸出或別人轉述的狀態。
- 對帳成功、沒有做到一半的換版或修復，以動作自己的檢查為準（`complete-recovery`，以及重開排程動作的 verify）。主機拒絕就是條件不成立，不改用別的指令繞過。
- 鎖是誰上的、為什麼上，看鎖自己的紀錄（第五節第 2 條上線之後才有）與 `timeline <日期>/control`。
- 不為了讓條件成立而去製造條件：不用 `safe-close`、`deactivate` 或任何方式平掉部位、停 Paper 或上鎖，來讓換版或解鎖的條件成立。帶著部位擋住換版時先問 Owner（等它出場，或 Owner 同意平掉）。

1. **查狀態、看紀錄。** `status`、`recovery-status`、`timeline`、`logs`、`dashboard-read`，以及之後加進指令單的讀 journal 動作。讀 journal 只限固定的 aiql 服務與 `aiql-alert`，有行數上限；輸出裡出現像秘密或原始帳號的內容，照 `2026-10-30-agent-host-max-allowlist.md` 第 4 項當成外洩處理。

2. **解鎖並重開排程。** 清除鎖（Recovery Gate）用 `complete-recovery`。重開排程用加進指令單之後的重開排程動作（`portfolio-recover` 的 verify 與 resume，先 verify 再 resume），只重開主機現行的那一版，不換版。下列條件全部成立才做：
   - 帳戶 0 口，當日與多日兩格都是 0；0 掛單；沒有狀態不明的委託或進場指令。
   - 對帳成功。
   - 沒有做到一半的換版或修復；有的話先照第 4 項收尾。做到一半的是成對修復（`portfolio-repair`）時不適用，先問 Owner。
   - 鎖的紀錄寫明它是主機自動上的，而且之後沒有人手動停過。`deactivate`、`safe-close`、`stop paper`、`recovery-order`、`replay-entry` 留下的鎖與暫停，不論是 Owner 在主機下的，還是 Agent 經指令單下的，都要 Owner 說可以才解。沒有紀錄、紀錄看不清楚、查不出鎖是怎麼來的，也先問。
   - 鎖或暫停的原因是下列三種之一，而且紀錄寫得出是哪一種：空手時查不到永豐（逾時、斷線）；換版失敗，而且已經照第 4 項收尾；程式中斷（逾時、被終止、主機重開機），而且中斷時沒有送單或取消的指令在途。其他原因都先問 Owner，包括第二節的重大異常、認證失敗、資料異常，以及紀錄只寫一般失敗、看不出是哪一種的。在途這樣判斷：中斷的是進場的指令，一律算在途；中斷的是平倉、歸零、取消或 `close-day` 這類可能送單或取消的指令時，只有中斷當下符合第五節第 1 條的「空手」，才算沒有在途；只讀永豐或只做對帳的指令中斷，算沒有在途；判斷不了的，一律算在途。
   - 主機沒有 Evidence 鏈無效的紀錄（Runtime 在資料庫旁留下的 `chain-invalid` 檔）。有的話一律不適用。
   - 上鎖之前排程是開著的。沒有鎖、只是排程停著的暫停，只有一種適用本項：換版失敗照第 4 項收尾之後、`resume_required` 是 true 的暫停。其他都不適用，先問 Owner，包括 `safe-close` 完成之後、`paused-validation`、成對升級保持的暫停，以及收尾結果的 `resume_required` 是 false。
   - 同一個台北日期，主機自動解鎖加上 Agent 依本項解鎖，合計已經 3 次，就不適用，先問 Owner。第五節第 2 條說的「停下來等 Owner」就是這個意思。次數查不出來時也先問。

   本項要等兩件事都上線才生效：鎖會寫明原因與來源（第五節第 2 條），以及重開排程的動作進了指令單（第 7 項）。在那之前，自動上的鎖和手動停的鎖在主機上看不出差別，解鎖與重開排程照舊先問 Owner；Owner 同意後，Agent 用 `complete-recovery` 解鎖，再用 `migrate-daily <現行 release>/paused-repair-<當日>` 重開，release 要和當下 `status` 顯示的現行版本完全相同；`migrate-daily` 結果的 `image_digest` 和換之前 `status` 顯示的映像不同時，立刻執行 `deactivate` 並告訴 Owner。

   回報寫明是哪個鎖、為什麼鎖、解鎖當下的狀態與結果。

3. **換版。** 指會改到正在跑的 Paper 的那一步：`migrate-daily`、`release`、`upgrade-paired`。事前的建置、`import-release`、`prepare-daily` 不算換版：它們不動正在跑的 Paper，不受下面時間與次數的限制，做法照 `docs/operations/paper-host.md`；但只用已經合併進 `main` 的 commit，而且只為了符合本項條件、或 Owner 已經核准的那一次換版才做。下列條件全部成立才做：
   - 換版前 Paper 正在跑：當下的 `status` 沒有鎖，交易排程是開著的。原本就停著的（不論是 Owner 停的、鎖住的、`paused-validation`、成對升級保持暫停的，或原因不明），不適用本項，先問 Owner。不用換版把停著的 Paper 重新開起來。`migrate-daily` 的結果裡 `paper_was_active` 不是 true，表示指令送到之前 Paper 已經被停下、換版把它重新開了起來：立刻執行 `deactivate`，並告訴 Owner。
   - 內容已經合併進 `main`。這一版的內容若含新功能、架構或共享契約變更、交易／Risk／Broker 行為改變，它的方案 Owner 已經核准。換版這個動作本身，符合本項全部條件時，本決定就是 Owner 的事先核准，不另提方案。
   - 內容不加新策略、不改策略參數（第六節第 4 條），也不含第二節的任何一項。
   - 與變更相稱的測試，由做換版的 session 在要換上去的那個 `main` commit 上跑過並通過，不等 GitHub Actions；GitHub Actions 已經對這個 commit 回報失敗時，先查明原因並修好。碰到 Risk、Broker、Execution 或 Paper 控制的，`safety-reviewer` 已通過。內容碰到 Live 相關程式的，另外要有 session 以外的獨立審查（`CLAUDE.md`）；沒有就先問 Owner。
   - 交易日台北時間 13:50 之後才開始。帳戶帶著留倉部位時，要在夜盤 15:00 開盤前換完：14:20 之後不開始，隔天再換。
   - 一個台北日期只換一次。當天換版失敗、已回到原版，當天不再試，隔天再換。
   - 換版過程中，主機用新版重跑當天 08:15 的盤前判斷並通過；不通過就由主機回到原版。用 `upgrade-paired` 時，請求要在收盤後產生、當天午夜前做完，過了午夜主機不做這個重跑。換版指令的輸出要有 `active_selector_rehearsal` 通過的紀錄；沒有就立刻回報 Owner，除了降低風險的動作以外不再做任何變更。
   - 主機程式自己的換版前檢查全部通過。不用停 Paper、上鎖或 `paused-*` 的切換去跳過其中任何一項。

   單獨的 `install-control`（只換主機上的控制程式）要求 Paper 已經暫停，主機也不做當天的重跑，不在自己做的範圍，先問 Owner；控制程式和 Runtime 要一起換時用 `upgrade-paired`。其他情況的換版（盤中的緊急修正、同一天第二次、需要跳過重跑）照舊先問 Owner，只執行 Owner 核准的那一次。回報寫明換上哪一版、結果、有沒有回到原版；帶著留倉部位換版時，另外寫明換版前後的部位一致。

4. **換版失敗的收尾。** 終態不明時，用原本那一次的請求或映像收尾：`upgrade-paired-recover`，以及進指令單之後的 `recover-release <原本那次的 exact image>`。不重送、不換目標。收尾的結果是暫停；之後能不能重開排程看第 2 項，收尾結果的 `resume_required` 是 false 時不重開，先問 Owner。部位、掛單或委託狀態不明時不適用：只做 Status 與 Reconcile，並問 Owner。帳戶帶著部位時，收尾之後立刻告訴 Owner；帶著部位的解鎖與重開排程照第二節。

5. **清硬碟。** 只刪舊的 Runtime 與 Dashboard 映像、舊的建版目錄與匯入暫存檔，保留現行、前一版與等待中的那一版。有做到一半的換版或修復時不清，也不刪 pending 紀錄引用的映像、控制包與請求檔。只經指令單的固定動作做；這個動作寫好並進指令單之後才適用。不碰 SQLite Evidence、Context、設定與秘密。

6. **重啟 Paper 程式與主機上連永豐的程式。** 用 `heal`：以同一個 exact image 重啟，有鎖或 Owner 已經停了 Paper 時不重啟 Paper。`start` 仍是 Owner 專屬。

7. **更新指令單。** 指令單是 AWS 上的 SSM Document `ai-quant-lab-agent-paper-ops`，它決定 Agent 能在主機上做哪些動作。下列條件全部成立才做：
   - 指令單能放哪些動作仍由 Owner 決定。這次核准加的是四個：換版失敗的收尾（`recover-release`）、解鎖後重開排程（只有 `portfolio-recover` 的 verify 與 resume）、清硬碟、讀 journal。`portfolio-recover` 的 `repair`、`recover-repair`、`verify-no-context`、`complete-no-context` 不在這次核准內，照舊不經指令單、只由 Owner 在主機執行。指令單分不出 `portfolio-recover` 請求裡的模式，所以加這個動作的 PR 必須讓主機拒絕這四種模式（例如做成由主機用當下的版本自己產生 verify 與 resume 請求的固定動作），而且讓這個動作只在帳戶完全空手時才重開、帶著部位時拒絕（第一批第 2 步上線之後，Owner 在主機下的 `portfolio-recover` 可以帶著多日部位重開，Agent 的這個動作不可以）；做不到就不加，另提方案。要再加別的動作或放寬參數，先另提方案給 Owner 核准。
   - 範本的修改已經合併進 `main`，更新用的就是 `main` 上那一份，參數全部沿用原值。
   - 一律先建 change set，不直接更新。change set 只有「指令單這一個資源被修改」一筆、沒有任何資源被取代或刪除，才執行；出現主機、磁碟、IAM、網路或其他資源，就不執行，問 Owner。範本裡主機映像的參數每次更新都會重新解析，可能排入替換主機，所以這一步不能省。執行後核對主機的 InstanceId 與開機時間沒有變，並用新的指令單跑一次 `status`。
   - 執行 change set 之前，把主機上現行的指令單和新的指令單逐項比對：動作清單、`argument` 的規則、執行的身分與程式路徑。和現行相比，只能多出 Owner 在決定裡點名核准的動作；有任何其他差異（包括放寬 `argument` 的規則、改執行身分或程式路徑）就不執行，問 Owner。回報附上這份比對。`tests/cloud/test_deployment_contract.py` 固定的動作清單，也只能多出同樣的動作。
   - 身分：Agent 平常的身分（`AIQuantLabAgent` 權限集與 GitHub 通道角色）被 IAM 邊界拒絕修改指令單與更新這個 stack，這道邊界不改。這一項只能用 Owner 2026-10-30 開放給 AWS 連接器的管理員登入做（`2026-10-30-identity-center-agent-login.md` 第 2 項），而且只做這一件事。
   - 被 IAM 或對話的自動安全審核擋下時，不換身分、不換別的 API（例如直接改 Document）再試，改請 Owner 在 AWS 主控台按一次，並請 Owner 照同一份 change set 核對。

### 二、仍然只有 Owner 能做

- 開 Live、第一次 Live、入金，以及 `stage-live`。
- 放或換任何秘密：永豐憑證、LINE token、FinMind 與其他金鑰；`refresh-secrets`，以及任何讀 `/etc/aiql/secrets` 或 `/run/aiql-secrets` 的方式。
- 照舊永不進指令單的主機動作：`stage-live`、`refresh-secrets`、`install-host-broker`、`bootstrap*`、`validate-shioaji`、`run-host-tool`、`start`、`switch-paper`，以及 `portfolio-recover` 的 `repair`、`recover-repair`、`verify-no-context`、`complete-no-context`。
- 提高資金、口數或 Risk 上限，換券商，改市場或商品範圍，改排程的時間或頻率。
- 帶著部位、有掛單或有狀態不明的委託時的解鎖與重開排程。Agent 可以先查清楚並說明狀況，但每一次都要 Owner 當下同意。帶著部位的解鎖不經指令單：Agent 能送的 `complete-recovery` 一律要求完全空手；第一批第 2 步上線之後，帶著多日部位的解鎖是只有 Owner 在主機能下的指令。
- 重大異常之後的重啟。下列都算 `CLAUDE.md` 說的重大異常，即使之後已經空手、對帳成功，重啟也要 Owner 明確批准：讀到永豐時發現部位、掛單或委託和帳本對不上；送單（進場、平倉）或取消的指令結果不明（例如進場指令逾時、被終止或沒有回報結果，無法確定有沒有送出）；Risk 或 Live 邊界異常（例如 Live 曾經啟動、Live 隔離狀態不明）；Evidence 鏈無效。空手、而且原因只屬於第一節第 2 項列出的那三種的鎖，不算重大異常，照該項處理。其他原因的鎖不論算不算重大異常，解鎖都先問 Owner。
- 建立或修改 IAM 角色與權限邊界，建立新的 AWS 資源。

### 三、仍然先問 Owner

- 補進場（`replay-entry`）與計畫性的停 Paper（`stop paper`）：只在 Owner 於對話中點名該次之後做。
- 單獨的 `install-control`。
- 不符合第一節條件的換版、解鎖、重開排程與收尾。

降低風險的動作照舊不用等，事後回報：`deactivate`、`safe-close`、`stop live`、`recovery-order`。它們留下的鎖與暫停要 Owner 說可以才解（第一節第 2 項），所以不能拿來當換版或解鎖的捷徑。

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
   - 每次上鎖都寫下原因、時間、哪一步、當時有沒有部位、有沒有送單或取消的指令在途（照第一節第 2 項的判斷；上鎖當下判斷不了就記為不明，不明當作在途）、上鎖前交易排程是不是開著、是自動還是手動。鎖上了之後又有人手動停，也要記下來。`status` 要看得到這份紀錄、當天主機自動解鎖與經 `complete-recovery` 解鎖各幾次，以及主機有沒有 Evidence 鏈無效的紀錄。
   - 主機每 5 分鐘檢查一次。鎖是自動產生的，原因是第一節第 2 項列出的「空手時查不到永豐」或「沒有送單或取消的指令在途的程式中斷」，帳戶空手、沒有掛單、沒有狀態不明的委託或進場指令、沒有做到一半的換版或修復，而且對帳成功，就自動解鎖並重開排程，同時發出警示。
   - 只恢復到上鎖前的樣子：上鎖前排程就停著的，不重開。
   - 一個台北日期，主機自動解鎖加上經 `complete-recovery` 的解鎖，合計最多 3 次，超過就停下來等 Owner。08:46 到 08:48、14:59 到 15:01 不動作。
   - 絕不自動解：手動停的、有部位或掛單、委託或進場指令狀態不明、換版或修復做到一半、沒有寫明原因的舊鎖、原因不是上面那兩種的鎖（包括第二節的重大異常），以及主機有 Evidence 鏈無效的紀錄時。
   - Owner 要它停手，照舊下停止指令即可：手動下的鎖不會被自動解。

### 六、換版規矩

這是預設的規矩。要破例（盤中的緊急修正、同一天第二次、用停 Paper 的方式換版、提前加策略或改參數），只有 Owner 當次明說才做。

1. 只在交易日收盤後（13:50 之後）換。
2. 一天一版。
3. 不用停 Paper 當作換版的手段。
4. 第 2 批（用真實一天的重播當換版門檻、錄永豐的真實回應、一個指令換版）驗收之前，不加新策略、不改策略參數。這延長了 `workspace/plans/2026-11-09-strategy-plugin-and-logging.md` 的「做 A、B 期間不加新策略」。
5. 同一份方案的 B3（策略引擎整理）往後排。
6. 換上去的只能是已經合併進 `main` 的精確 commit，而且與變更相稱的測試由做換版的 session 在那個 commit 上跑過並通過，不等 GitHub Actions；GitHub Actions 已經對這個 commit 回報失敗時，先查明原因並修好。在 Paper 階段，這一條取代規則文字裡的「`main` 上 CI 全綠」。

## 取代與修訂的舊規定

舊決定的檔案不改寫，以下列對照為準。

- `2026-10-28-agent-host-commands.md`
  - 第 3 項（IAM 邊界拒絕修改 Document 與更新這個 stack）：不變。第一節第 7 項用的不是受這道邊界約束的身分，而是 `2026-10-30-identity-center-agent-login.md` 第 2 項的管理員登入。
  - 第 4 項（換版類指令只執行 Owner 已核准的那次換版）：改為第一節第 3 項。符合條件時 Agent 自己做並事後回報；不符合時照舊只執行 Owner 核准的那一次。該項提醒過的風險（一般的 `migrate-daily` 會把暫停中的 Paper 重新開起來）由第 3 項第一個條件處理：原本停著的不適用。
  - 第 6 項（`complete-recovery` 的條件）：併入第一節第 2 項，條件變多，並加上重開排程。第 2 項生效之前照舊，而且照 Owner 2026-11-05 的話要當下同意。
  - 第 7 項「永不進白名單」：只拿掉兩個，`recover-release`，以及 `portfolio-recover` 的 verify 與 resume（重開排程）。`portfolio-recover` 的其他模式與清單其餘各項照舊。
  - 第 8 項「Stack 更新由 Owner 在 CloudFormation 主控台執行」：只更新指令單的那一種改為第一節第 7 項，其他 stack 更新照舊由 Owner 做。
- `2026-10-29-agent-host-deploy.md`
  - 第 3 項（`install-control`、`upgrade-paired` 只執行 Owner 核准的那一次換版）：`upgrade-paired` 改為第一節第 3 項；單獨的 `install-control` 不變，仍要 Owner 核准該次。
  - 第 5 項裡 Stack 更新由 Owner 執行的部分：只更新指令單的那一種改為第一節第 7 項。
- `2026-10-29-paper-migration-window-removed.md`：程式照舊不限時窗。Agent 換版的預設改為交易日 13:50 之後、一天一次（第六節），其他時間的換版先問 Owner。
- `2026-10-30-agent-host-max-allowlist.md`
  - 第 2 項（永不進白名單的清單）：同樣只拿掉 `recover-release` 與 `portfolio-recover` 的 verify、resume，其餘照舊。
  - 第 3 項裡「和換版一樣」所指的換版核准：改為第一節第 3 項。`replay-entry` 與 `stop paper` 要 Owner 點名該次，不變。
  - 第 6 項（CloudFormation stack 更新等 AWS 層的寫入仍由 Owner 執行，理由是「讓 Agent 能更新 stack 就等於能自己改白名單」）：只更新指令單的那一種改為第一節第 7 項，其他照舊。該項擔心的事（Agent 能更新 stack 就等於能自己改白名單）在機制上還在：用管理員登入時沒有 IAM 擋。第 7 項用三件事約束：指令單能放哪些動作仍由 Owner 決定、執行前逐項比對新舊指令單、回報附上這份比對。
- `2026-10-30-identity-center-agent-login.md`：不變。第 3 項說的 IAM 邊界照舊拒絕修改 Document；第一節第 7 項用的是它第 2 項的管理員登入，只做更新指令單這一件事。
- `2026-11-06-github-host-command.md`
  - 第 4 項裡 `migrate-daily`、`release` 仍要 Owner 對該次動作核准的部分：改為第一節第 3 項；`prepare-daily` 是事前準備，跟著它所屬的那次換版。`portfolio-recover` 不在任何 Document 內的部分：改為它的 verify 與 resume 可以加進指令單。`complete-recovery` 的條件改照第一節第 2 項。`replay-entry`、`stop paper`、`stage-live`、秘密與 `bootstrap*` 不變。
- `2026-11-11-agent-merges-own-pr.md`
  - 「明確不包含」第一點「換版、`replay-entry`、停 Paper 仍要 Owner 對該次動作的同意；解 Recovery Gate 要 Owner 當下同意」：換版與解鎖改照第一節第 2、3 項，`replay-entry` 與停 Paper 不變。合併 PR 本身仍然不是換版許可，換版要符合第 3 項的每一個條件。
  - 第 3 項（測試在 session 內跑，不等 GitHub Actions）原本只談合併 PR；第六節第 6 條把同一個做法用到 Paper 階段的換版。該決定寫的「是否要關掉 CI 未決定」不變，GitHub Actions 本身不動。
- `2026-10-27-aws-paper-host.md` 第 5 項（D3）「AWS 資源由 Owner 在 CloudFormation 主控台建立」：不變，只有第一節第 7 項的指令單更新例外。
- Owner 2026-11-05 在對話說的「不能擅自關安全鎖」：第一節第 2 項生效之後，縮小為「符合第一節第 2 項條件的空手鎖 Agent 可以解，符合第五節第 2 條的由主機自動解；其餘的鎖仍要 Owner 當下同意，並說明是哪個鎖、為什麼鎖」。生效之前照原話。

## 不變的底線

`CLAUDE.md`「交易安全」全部照舊：Risk 拒絕不可覆寫；Broker Tool 是唯一券商出口；委託狀態不明時只做 Status 與 Reconcile，不重送；Live 關閉；不讀、不輸出、不記錄秘密；重大異常後重啟要 Owner 明確批准；被拒時改走安全路徑，不找繞道。

本決定只改「要不要先問 Owner」，不放寬主機程式任何一個動作原有的檢查。第一批第 1、2 步對「必須完全空手」的修改，依已核准的方案另走各自的 PR。`CLAUDE.md`、Runtime 讀的 `rules/`、`.claude/hooks/guard.py`、`.claude/settings.json` 與 IAM 邊界不在本變更內。

## 影響檢查

1. 權限、資金與 Live 邊界：Live 與入金不變；資金、口數與 Risk 上限不變；策略名單與 Context 不變。改變的只有 Paper 主機動作「要不要先問」的界線。
2. Risk、Broker、Execution、Reconciliation：本變更不改任何程式。第五節兩條規則的程式另走 PR，各自附測試與 `safety-reviewer`。
3. Context、Policy、Strategy、CLI Contract：不變。指令單要加的四個動作另走 PR，加進去之前照舊。
4. 部署、排程、回滾與測試：換版多了時間與次數的限制（收盤後、一天一次），也多了「換版前 Paper 要正在跑」。換版前的測試條件由「`main` 上 CI 全綠」改成「做換版的 session 在那個 commit 上跑過」，這是放寬，見下一節第 1 點。排程的時間與頻率不變；空手時查永豐的間隔改 15 分鐘屬於第五節第 1 條。回滾見下。
5. 秘密、通知與資料安全：秘密的規則不變。LINE 通知是通知政策的改變，在第一批第 6 步另附決定，取代 `2026-10-27-aws-paper-host.md` 第 6 項（D4）的「不推播」。

## 明確不包含

- 開 Live、提高任何上限、改策略名單或 Context。
- LINE 通知（第一批第 6 步另附決定）與 Paper 改本機模擬成交（第 4 批）。
- `CLAUDE.md`、Runtime 讀的 `rules/`、`guard.py`、`.claude/settings.json`、IAM 邊界與 GitHub 通道角色的任何修改。
- 指令單內容的實際修改：四個動作的程式與範本另走 PR。
- 關掉或刪除 GitHub Actions。
- 研究機與 crypto-quant-lab 的主機。

## 和 Owner 看過的方案文字不同的地方

方案的「授權決定書的內容」一節是 Owner 2026-11-12 16:53 同意的。寫成正式文字、並經過兩輪獨立檢查之後，有下面幾點不同。

放寬的只有一點，請 Owner 特別看：

1. 換版前的測試條件。規則原本寫只部署「`main` 上 CI 全綠的精確 commit」。本檔改成測試由做換版的 session 在要換上去的那個 commit 上跑過，不等 GitHub Actions（第六節第 6 條）。依據是 Owner 2026-11-11 16:53 說的「不要再用Ci 有問題 你在session看就好了」；那句話當時只寫進合併 PR 的決定，用在換版上是本檔新寫的。Owner 不同意的話，這一條改回「CI 全綠才換版」，其餘不受影響。

要 Owner 知道的做法有一點：

2. 更新指令單（第一節第 7 項）用的是 Owner 10/30 開放給 AWS 連接器的管理員登入，因為 Agent 平常的身分被 IAM 擋住，而這道擋不改。用這個登入時，指令單能放哪些動作在機制上沒有東西擋 Agent，只靠本檔的文字、執行前逐項比對新舊指令單，以及附上比對的回報。Owner 不同意的話，這一項改成一律由 Owner 在主控台按。

其餘都是把條件寫得更細或更緊，沒有多開放任何動作：

3. 解鎖並重開排程（第一節第 2 項）要等「鎖寫明原因」和「重開排程的動作進指令單」都上線才生效，在那之前照舊先問。原因是現在自動上的鎖和手動停的鎖在主機上長得一樣，分不出來。
4. 第一節第 2 項多了條件：沒有做到一半的換版或修復；鎖的紀錄寫明是自動上的、之後沒有人手動停過；上鎖前排程是開著的；同一天主機和 Agent 合計解鎖滿 3 次就先問。指令留下的鎖不論誰下的，一律先問。
5. 只解三種原因的鎖：空手時查不到永豐、換版失敗收尾之後、沒有送單或取消的指令在途的程式中斷。其他原因先問 Owner，主機也不自動解；主機有 Evidence 鏈無效的紀錄時一律不解。第二節另外寫明什麼算 `CLAUDE.md` 說的重大異常：對不上、送單或取消的結果不明、Risk 或 Live 邊界異常、Evidence 鏈無效。方案沒有這些，是為了讓「空手鎖可以解」和 `CLAUDE.md` 不互相矛盾。第五節第 2 條另外多兩句：只恢復到上鎖前的樣子；之後的手動停止要記下來。
6. 換版（第一節第 3 項）寫明事前的準備（建置、匯入、準備候選）不算換版、不受收盤後的時間限制，但只為了符合條件或 Owner 已核准的換版才做。換版本身多了條件：換版前 Paper 要正在跑，送出之後才發現它原本停著，就立刻停回去並告訴 Owner；內容不加新策略、不改參數、不含只有 Owner 能決定的事；碰到 Live 相關程式要有 session 以外的審查；「一天一版」寫成一個台北日期只換一次、失敗當天不再試；帶著留倉部位時 14:20 之後不開始；要有主機重跑通過的紀錄。單獨的 `install-control` 不在自己做的範圍。
7. 不為了讓條件成立而去製造條件（第一節開頭）。這是方案第 1 步「不會自己平」的同一句話，寫成通則。
8. 更新指令單（第一節第 7 項）多了限制：指令單能放哪些動作仍由 Owner 決定，這次只核准四個；「重開排程」只含 `portfolio-recover` 的 verify 與 resume，而且只在完全空手時才重開；先看 change set，只改到指令單才執行；執行前逐項比對新舊指令單；被擋下時不換路徑。
9. 換版規矩（第六節）寫明是預設，破例只有 Owner 當次明說；`2026-10-29-paper-migration-window-removed.md` 列為被縮小的舊決定。
10. 取代清單多列幾處說同一件事的舊文字：`2026-10-28` 第 6 項、`2026-10-29` 第 3 項與第 5 項、`2026-11-06` 第 4 項。
11. 帶著部位的解鎖（第二節）。方案寫的是「要你當下同意」。第一批第 2 步的實作把它做成只有 Owner 在主機能下的指令，Agent 的指令單送不出去，本檔照這個寫。要改成 Owner 同意後由 Agent 代下，得把這個動作加進指令單，本檔沒有做；Owner 要的話說一聲，另外補。

## Rollback

Owner 說一句即可收回第一到四節與第六節：另立一份決定寫明恢復先問，把本檔 `status` 改為 `superseded`，並把同一變更改過的規則文字改回。只收回第六節第 6 條時，把規則文字改回「`main` 上 CI 全綠」。第五節的兩條規則上線之後要收回，換回前一版程式。

## 狀態

- 2026-11-12：`proposed`。本檔的文字等 Owner 在對話確認。確認之前，換版與解鎖照舊先問 Owner。
- 2026-11-13：`approved`。Owner 於 2026-11-13 09:23（台北時間）在對話的決定卡「確認這份授權決定書的文字嗎?」選了「確認」。卡片上另有「確認，但換版前仍等 CI」的選項，Owner 沒有選，所以「和 Owner 看過的方案文字不同的地方」第 1 點照本檔生效。他確認的是 commit `f9b7eed` 的文字；之後只改了 `status`、`decision_source` 的最後一句、本節這一行，以及方案檔裡說明已經確認的一句。本檔合併進 `main` 之後生效。
- 確認後就生效的：第一節第 1 項（讀 journal 除外）、第 3 項、第 4 項的 `upgrade-paired-recover`、第 6 項、第 7 項，以及第二、三、四、六節。
- 第一節第 2 項：等第五節第 2 條上線，而且重開排程的動作進了指令單。
- 第一節第 1 項的讀 journal、第 4 項的 `recover-release`、第 5 項：等各自的動作進了指令單。
- 第五節的兩條規則：等第一批第 3、4 步上線。
- 還沒觀察到的：更新指令單時，範本裡主機映像的參數會不會排入替換主機（`not_observed`）。第一次更新前以 change set 為準。
