---
decision_schema_version: 1
decision_id: line-notification-20261113
date: 2026-11-13
owner: Repository Owner
status: approved
decision_source: On 2026-11-12 the Owner answered the eight-item decision page at 15:08 Taipei with "我的決定：1A 2A 3A 4A 5A 6A 7A 8A" (item 5 is LINE notification), at 16:53 chose "照做" on the card "照這份第一批方案與決定書內容開始做嗎？" for workspace/plans/2026-11-12-batch1-stop-self-locking.md, whose step 6 is this notification, and at 17:08 wrote in the project thread "line bot要與台股網格的共用". Replacing D4 rests on workspace/decisions/2026-11-12-paper-stage-agent-authority.md, whose text the Owner confirmed on 2026-11-13 at 09:23 Taipei by choosing "確認" on the card "確認這份授權決定書的文字嗎?" and whose impact check item 5 says the LINE notification is a change of notification policy, decided separately in batch 1 step 6, replacing the "不推播" of item 6 (D4) of 2026-10-27-aws-paper-host.md. On 2026-11-13 at 14:56 the Owner chose "照方案做" for one bot per strategy (workspace/decisions/2026-11-13-one-bot-per-strategy-dry-run.md, whose item 6 says the LINE notification continues and is later connected to the bots) and at 15:51 chose "不特地換,之後順便帶上" on the card "要不要為了 LINE 通知替舊系統換一版?". What this file marks as the Agent's choice or reading, and the monthly numbers under "還沒定的數字", are not decided by the Owner.
supersedes_in_part:
  - item 6 (D4) of aws-paper-host-20261027, and "告警推播" in its "明確不包含"
authority_effect: no_change_to_paper_or_live_authority
investment_decision: false
risk_approval: false
execution_authorization: false
live_effect: none
---

# Paper 主機的告警用 LINE 推播給 Owner

告警原本只寫在主機上，Owner 要問 Agent 或上主機才知道出了什麼事。這份決定讓主機自己把重要的事推到 Owner 的 LINE。

## Owner 決定

來源是 2026-11-12 16:53 核准的第一批方案第 6 步、17:08 的一句話，以及 2026-11-13 09:23 確認的授權決定書（`2026-11-12-paper-stage-agent-authority.md` 影響檢查第 5 項：LINE 通知另附決定，取代 D4 的「不推播」）。

1. Paper 主機把告警推播到 Owner 的 LINE。這取代 `2026-10-27-aws-paper-host.md` 第 6 項（D4）「告警維持主機 spool 與 journald，不推播」，以及同檔「明確不包含」裡的「告警推播」。主機上的告警檔與 journald 照舊保留，LINE 是多出來的一條。
2. 三種訊息：出事當下一則（上鎖、提早收盤、自動解鎖、換版失敗）；每個交易日 08:35 一則「今天能不能交易」；收盤後一則當日報告（有沒有交易、損益、有沒有警示）。
3. 同一件事一天只發一次，一天最多 20 則。發不出去只記錄，不影響交易。
4. channel token 與 LINE 使用者 ID 由 Owner 親自放到 Paper 主機。Agent 不讀、不輸出、不記錄。
5. 退回方式：把 Paper 主機上的 token 拿掉就不發，系統其他部分不受影響。
6. 和台股網格共用同一個 LINE 官方帳號（「line bot要與台股網格的共用」），不另開新的。

## 和「一個策略一個 bot」的關係

這份決定寫好之後、合併之前，方向改了（`2026-11-13-one-bot-per-strategy-dry-run.md`）：

- 2026-11-13 14:56 Owner 選「照方案做」。該決定第 6 項寫 LINE 通知繼續，之後改接到 bot；現行 Paper 在新 bot 跑滿 5 個交易日之前照常運作，不再投入修改。
- 2026-11-13 15:51 Owner 在「要不要為了 LINE 通知替舊系統換一版?」選「不特地換,之後順便帶上」。所以這裡的程式只合併進 `main`：現行 Paper 有別的理由換版時才跟著上主機，在那之前主機上沒有這個功能。兩個 LINE 檔等新 bot 的通知接好再請 Owner 放。
- 本檔「實作」以下寫的是現行 Paper 主機的做法。Agent 的解讀：新 bot 的通知沿用上面第 1 到 6 項與「共用之後的做法」；它在主機上怎麼跑由新 bot 的方案決定，不在本檔範圍。

## 共用之後的做法

下面四點是 Agent 依第 6 項寫進方案「核准後的修訂」的做法，Owner 沒有逐條確認；它們都是比較保守的限制，沒有擴大任何權限。

- 台指期的每一則開頭標「【台指期】」，在同一個聊天室和網格的訊息分得開。
- 台指期只發通知、不收指令。聊天室裡打的字照舊只有網格會回。
- 兩套程式各自直接向 LINE 發送，互不依賴。網格的檔案、主機與設定不動。
- 兩邊共用每月可發的則數，網格有實單，它的通知優先：台指期另設每月上限，到了上限就停發例行的兩則（08:35 與收盤後），只留出事當下的通知。

## 還沒定的數字

每月上限要等 Owner 看過 LINE 後台的每月則數再定。在那之前程式用兩個暫定值，改數字只改 `internal/papercontrol/line_notify.go` 的常數，走 PR。

- 例行兩則：當月已發 60 則就停。一個月約 21 個交易日，例行兩則約 42 則，其餘留給出事通知。
- 全部訊息：當月已發 80 則就全停，到下個月才恢復。**這一條不在 Owner 核准的方案裡，是 Agent 加的保護。** 方案只說到上限時停發例行兩則；沒有總上限的話，連續出事的月份可以把和網格共用的額度用完。Owner 不要這一條或要別的數字，說一聲就改。

## Agent 選的時間與頻率

方案只寫了「08:35」與「收盤後」。下面是 Agent 為了做到那三種訊息選的，Owner 要改說一聲，改 `line_notify.go` 的常數與 `deploy/host/aiql-line-notify.timer`，走 PR。

- 每分鐘檢查一次，在每分鐘的第 40 秒（避開第 0 秒的交易 tick）。這是主機上新增的一個排程，不是交易排程。
- 早上那一則在 08:35 到 09:30 之間發；08:15 的盤前判斷還沒有結果時等到 08:45。
- 收盤報告在 14:35 到 23:00 之間發；15:05 帳還沒結出來就照實寫；收盤後正在換版時等它做完，最晚 16:00 發。
- 一次檢查最多發 5 則，一則最多列 10 件事，安全鎖的通知一天最多 6 則，一則最多試 3 次，超過 6 小時的事不再即時發，兩個 LINE 檔連續 10 次檢查都不能用才算斷線。

## 實作

以下是 Agent 在核准範圍內決定的細節，程式在 `internal/papercontrol/line_notify.go`、`line_notify_messages.go`，測試在 `line_notify_test.go`。

### 怎麼跑

- 主機多一個每分鐘跑一次的檢查（`aiql-line-notify.timer`），執行 `aiql-agent-paper line-notify run`。它不在交易 timer set 裡，暫停或恢復 Paper 不會動它。
- 每次檢查只讀主機已有的東西：Owner 的兩個 LINE 檔、告警檔、安全鎖的檔案在不在、紀錄鏈無效與換版進行中的標記檔在不在、watchdog 上一次的結果與它自己的排程開著沒有、交易排程開著沒有、Dashboard 的唯讀資料（部位與當日損益），以及必要時問一次 Runtime 的行事曆。它不呼叫券商、不跑 `status`、不拿任何交易鎖或控制鎖，只寫自己的狀態檔 `/var/lib/aiql-host/line-notify/state.json`，另外用自己的鎖檔 `/var/lib/aiql-host/line-notify.lock` 確保同時只有一個檢查在跑。
- 一次檢查最多 50 秒，systemd 用 `Nice=10` 與 IO `idle` 執行，讓路給主機上其他工作。發不出去只回報結果，不會讓任何交易服務失敗；只有「自己的狀態檔寫不進去」會讓這個檢查以失敗結束，而且那時一則都不發（不然每分鐘會重發同一則）。
- 隨 Host 控制包安裝。這個 timer 什麼時候打開：
  - 單獨安裝控制包（`install-control`）而且內容有變更時，安裝提交之後打開。內容相同的重裝什麼都不改。
  - 成對升級（`upgrade-paired`）要整個升級正常完成才打開，是它做的最後一件事。升級失敗回滾時不打開：這次才帶來的單元連同其他新單元一起移除，原本就在的維持原樣。
  - 升級已經提交、但最後是由清理或復原路徑收尾時（`cleanupCommitted`、`RecoverUpgrade`）不打開。那兩條路徑不改任何排程，這是既有的安全規則（`.claude/rules/paper-runtime.md`「成功後不回滾」）。之後下一次安裝有變更的控制包會打開，或 Owner 手動執行 `sudo systemctl enable --now aiql-line-notify.timer`。
  - 打開失敗不影響安裝或升級的結果。

### 發什麼

- **出事當下。** 一次檢查看到的事合成一則。會發的有：安全鎖鎖上、安全鎖解開（附排程有沒有重開）、提早收盤且已確認帳戶安全、換版失敗（附有沒有回到原版與錯誤代碼）、換版後清理沒做完、盤前判斷失敗或改用備援、盤中檢查失敗、安全收盤沒有完成、主機健康檢查沒過與恢復。程式不認得的失敗種類照樣發，寫成「警示 類別／狀態」。
  - 方案只點名四種（上鎖、提早收盤、自動解鎖、換版失敗）。其餘幾種是 Agent 依「出事當下一則」加的，都是主機本來就記成失敗的告警。
  - 只需要看一眼的告警（例如空手時連不上永豐而略過、收盤後檢視待確認）不即時發，列在收盤報告。正常的通知不發。
  - 安全收盤會先放上安全鎖、確認帳戶安全後自己拿掉。只被一次檢查看到的鎖不通知；連續兩次檢查都在才發「鎖上了」，所以上鎖通知最多晚一分鐘。解鎖馬上發。
- **每個交易日 08:35。** 「今天可以交易」「今天不能交易：原因」或「今天要注意：原因」，後面列正常的項目與目前部位。
  - 不能交易的原因：安全鎖鎖著、紀錄鏈無效（Runtime 會拒絕所有進場）、排程關著。
  - 要注意的原因：排程狀態讀不到、主機健康檢查沒過或讀不到結果、盤前判斷失敗、改用備援或還沒有結果、行事曆讀不到。
  - 「主機檢查正常」只在三件事都成立時才寫：健康檢查自己的排程開著、主機開機後它跑完過、最後一次的結果是成功。排程停著，或開機後還沒跑過，寫「主機健康檢查讀不到結果」（systemd 對沒跑過的檢查也顯示成功，不能當成正常）。檢查正在跑的那一刻，沿用上一次告訴 Owner 的結果。
  - 休市日不發。只有 Runtime 的行事曆能說今天休市，而且行事曆要涵蓋到今天。平日讀不到行事曆時照發並寫明讀不到；週末讀不到就不發。
- **收盤後。** 等當天的帳結出來就發：平倉幾筆與淨損益、今天新進場幾口、目前留倉幾口與未實現損益、今天的警示、安全鎖與排程的狀態；主機健康檢查當下沒過、紀錄鏈無效、換版還在進行時各多一句。只有確認是交易日才發：當天有盤前判斷的結果（失敗的不算），或行事曆在日盤時段內回答今天開市。
- 接上 LINE 的第一次檢查發一則「LINE 通知接上了」，一天最多一則。接上之前發生的事不補發。Owner 可以用 `sudo aiql-agent-paper line-notify test` 發一則測試訊息。這兩種都算在上限裡。
- 兩個 LINE 檔連續 10 次檢查（約 10 分鐘）都不能用才算斷線：斷線期間發生的事之後不補發，重新接上時當成新的連線。少於 10 次（例如正在換檔）不算斷線，檔案回來後照常發這段時間的事。
- 狀態檔讀不到時從頭開始，壞掉之前發生的事不補發。第一則改成「通知的計數紀錄讀不到，已經重新開始」；因為當月發過幾則已經不知道，當月不再發例行兩則（計數直接記成 60），出事的通知照發。

### 「同一件事一天只發一次」怎麼算

這是 Agent 的解讀：

- 同一種告警（同一個類別與狀態）一個台北日只即時發一次，之後幾次算進收盤報告的次數。換版失敗分兩種各發一次：已回到原版的，和還沒收尾、需要處理的。
- 主機健康檢查「沒過」與「恢復」一天各一次。當天第二次沒過不再即時發；收盤時還沒過，收盤報告會寫。
- 安全鎖每次鎖上與解開都發，因為每一次都要有人處理；一天最多 6 則，超過的只記錄。
- 超過 6 小時還沒發出去的告警不再補發。收盤報告列的是當天全部的警示，所以報告之前發生的還是看得到；報告之後才發生的就只留在主機的告警檔。

### 上限與重試

- 一天最多 20 則；每月上限見「還沒定的數字」。被上限擋掉的訊息只記錄，不排隊。
- 發不出去分三種：
  - **連不上 LINE**（請求沒有送出去）：不算一次嘗試，也不佔則數。這一則和它後面的都等下一分鐘再試，直到連得上。上鎖通知因此不會因為主機暫時連不上 LINE 而漏掉。
  - **LINE 明確拒絕**（token 不對、則數用完或發太快、內容被拒）：算一次，下一分鐘再試，3 次後放棄。
  - **不知道 LINE 收到沒有**（送出去了但沒有回應，或 LINE 回伺服器錯誤）：算一次，而且當成已經發出，計入當日與當月則數一次。下一分鐘再試，3 次後放棄，並當成 Owner 可能已經收到。
- 放棄的訊息不再發，它講的事也算講過了，上鎖通知也一樣。這時 08:35 那一則與收盤報告仍會寫安全鎖鎖著。
- 重試帶同一個 LINE 重送鍵（`X-Line-Retry-Key`），LINE 已經收過就回 409、不會送第二次；重送鍵 24 小時有效（LINE Developers 文件〈Retrying an API request〉，2026-11-13 讀）。出事通知的重送鍵連同那段原文第一次送出的時間一起算：一個鍵只對應一段原文，同一件事之後重新通知（例如斷線後又發生一次）用的是新的鍵，不會被 LINE 當成重複而不送。
- 出事通知第一次送出前，文字先記在狀態檔。重試送的是同一段原文，之後才發生的事放在下一則。原文裡講過的安全鎖與主機檢查不會再講一次，等到跨過午夜才送出去也一樣。等了超過 6 小時的出事通知不再發：告警照上一節處理；安全鎖或主機檢查的狀態如果還在，而且 LINE 確定沒收過，會用當下的時間重新通知。
- 每一則送出前，狀態檔先記下「正要送這一則」。檢查在送出之後、記下 LINE 的回應之前被中斷時（主機重開、程式被停、狀態檔寫不進去），下一次檢查把那一則當成「不知道 LINE 收到沒有」：計入則數一次，用同一個重送鍵再送。
- 例行兩則重試時用當下的資料重寫。08:35 那一則過了 09:30、收盤報告過了 23:00 還發不出去就不發了。
- LINE 回 429 可能是當月則數用完，也可能是短時間發太多，程式不分辨，一律記成 `line_limit_reached`。

### 秘密與送出去的內容

- 兩個檔由 Owner 放在 `/etc/aiql/secrets/`：`LINE_CHANNEL_TOKEN` 與 `LINE_OWNER_ID`（檔名和網格的設定名稱相同），root 專用、0400。少一個、內容不合格，或目錄權限不對，就一則都不發。
- 每次檢查都讀這兩個檔，所以刪掉 token 一分鐘內就停發。值只留在那一次檢查的記憶體裡，只用在對 LINE 發送網址的那一個請求：不複製到 `/run/aiql-secrets`、不給任何容器或子程序、不進 journal、不進狀態檔。方案的查證筆記原本寫要加進 `refresh-secrets` 的複製；實作沒有這樣做，因為讀它的是 root 自己的控制程式，tmpfs 的副本是給非 root 的讀者用的，多複製一份只會多一個放 token 的地方。
- 指令的輸出只有計數、日期、訊息的代號與失敗類別。狀態檔另外會暫存一則還沒確認送達的出事通知的文字（和送到 LINE 的內容相同），送達或放棄後清掉，以及正在送的那一則的代號。兩者都沒有 token 或使用者 ID。`line-notify status` 只回報兩個檔是 `present`、`missing` 或 `invalid`。
- 送到 LINE 的內容只有：日期與時間、告警種類的固定中文名稱、失敗原因的大類（券商或資料來源、市場資料、程式自己）、換版失敗的公開錯誤代碼、平倉筆數、損益金額、口數，以及安全鎖、排程、主機檢查的狀態。程式不認得的告警種類會寫出主機自己記的類別與狀態代號（小寫英數的固定代號）。沒有帳號、委託編號、策略名稱或任何秘密。
- 只連 LINE 的發送網址，不走 proxy，不跟隨轉址。

### 誰能執行

- `line-notify` 會讀 `/etc/aiql/secrets`，所以不進 Agent 的主機指令單，只由主機自己的 timer 與 Owner 執行（`2026-11-12-paper-stage-agent-authority.md`：任何讀秘密檔的方式只屬於 Owner）。
- Agent 從 `status` 的 `line_notify` 看得到：上一次檢查時兩個檔是不是都能用（`configured`，只有是或否）、上次檢查的時間、當日與當月已發則數與最後一次發送失敗的類別。那一段只讀狀態檔，不開 Owner 的兩個檔。

## 已知的限制

- 放棄的訊息不補發（見「上限與重試」）。LINE 拒絕或一直沒回應時，一則上鎖通知可能就這樣沒送到；08:35 那一則與收盤報告是第二道。
- 升級由清理或復原路徑收尾時，timer 不會自動打開（見「怎麼跑」）。
- 狀態檔在接上 LINE 之前就壞掉時，接上後的第一則會是「計數紀錄讀不到」而不是「接上了」，而且當月不發例行兩則。
- 通知在當天 15:00 以後才接上、當天又沒有盤前判斷的結果時，確認不了是不是交易日，當天沒有收盤報告。
- 收盤報告發出之後才發生、又連續 6 小時發不出去的告警不會出現在 LINE，只留在主機的告警檔與 `status`。
- 時間以主機的時鐘為準。

## 明確不包含

- 接收指令或回覆訊息：沒有 webhook。
- Paper／Live 權限、Risk 上限、Broker、交易排程或任何交易行為的改變。
- Live 的通知（Live 關閉）。
- Email、Telegram 或其他通道。
- Agent 讀取、放置或更換 LINE 的 token 與使用者 ID。
- 網格專案的程式、主機與 LINE 設定。
- 為了這個功能替現行 Paper 換版（Owner 2026-11-13 15:51 的選擇）。

## 影響檢查

1. 權限、資金與 Live 邊界：不變。
2. Risk、Broker、Execution、Reconciliation：不碰。通知是非同步治理（`.claude/rules/paper-runtime.md`），不延遲、不阻止、不改寫任何交易安全終態。
3. Context、Policy、Strategy、CLI 與 Runtime caller：Host 多一個指令 `line-notify <run|status|test>`，`status` 多一段 `line_notify`；讀 Dashboard read API 既有的兩條路徑與 Runtime 既有的 `exchange-date`。Runtime 的程式不變；`rules/security.md` 多一段文字，`rules/` 整個目錄會複製進映像，所以那段文字隨下一個 Runtime 映像帶上，不改變任何行為。
4. 部署、Automation、回滾與測試：新增一個非交易的 timer，隨 Host 控制包安裝與回滾。合併不會部署。測試用假的 LINE 伺服器走過三種訊息、不重複、每日與每月上限、三種發不出去的情況、送到一半被中斷、跨過午夜才送出、發不出去不影響交易、不補發、斷線與重新接上、狀態檔損壞與寫不進去，以及安裝、成對升級、回滾與收尾各自會不會動這個 timer。
5. Secret、通知與資料安全：見「秘密與送出去的內容」。`rules/security.md`、`.claude/rules/tools-cli.md` 與 `docs/operations/paper-host.md` 同步更新。

## Rollback

- 停發：Owner 在主機刪掉 `/etc/aiql/secrets/LINE_CHANNEL_TOKEN`，一分鐘內生效。timer 照跑但什麼都不發。要整個關掉就 `sudo systemctl disable --now aiql-line-notify.timer`；之後每次安裝有變更的 Host 控制包、每次成對升級正常完成都會再把它打開，所以長期停發請用刪檔。
- 退回沒有這個功能的舊控制包時，舊安裝程式不認得這個 timer，會把它留在主機上每分鐘失敗一次（只在它自己的 journal，不影響其他服務）。這時由 Owner 執行上面那行 `disable`。
- 撤回這份決定：Owner 說一句，另建新版 Decision，移除程式與單元。

## 尚未觀察

- 從主機真的發一則到 LINE（`not_observed`）。
- 主機上的 systemd 單元與每分鐘檢查（`not_observed`）。
- 主機的 systemd 對跑完的健康檢查留下的結束時間（`not_observed`）。程式照 systemd 的規則用它判斷健康檢查跑完過沒有；上主機後 08:35 那一則如果天天寫「主機健康檢查讀不到結果」，就是這一項和預期不同。
- 線上 Paper 容器的 read API 回的欄位（`not_observed`；測試對照的是前端契約檔）。
- LINE 後台的每月則數（`UNKNOWN`，等 Owner 看）。
