---
decision_schema_version: 1
decision_id: bot-host-actions-and-market-service-20261113
date: 2026-11-13
owner: Repository Owner
status: approved
decision_source: On 2026-11-13 at 15:51 Taipei the Owner chose "同意" on the decision card "同意在主機指令清單加「開、關、查 bot」三個動作嗎?" in the project thread; its stated consequence was "我可以自己在 Paper 主機開、關、查 bot,不用你貼指令;只管模擬 bot,碰不到下單、鎖和現行 Paper。" and the other option was "不加,我自己在主機下指令" ("每次開關 bot 我給你一行指令,你到主機貼上執行。"). At 16:30 Taipei the Owner chose "同意,改用行情程式" on the card "同意 bot 改向主機上一個常駐的行情程式讀報價嗎?"; its stated consequence was "主機多一個只讀行情的程式,登入永豐一次給所有 bot 共用,舊 Paper 不受影響;最快週一收盤後上主機。" and the other option was "不加,先用舊通道" ("只有 D1 一個 bot 能先上,每讀一次報價登入永豐一次並和舊 Paper 共用通道;要補其他 bot 時還是得改。"). The message posted with the second card at 16:04 gave the three reasons the existing gateway channel cannot serve the bots; they are repeated under 背景. The same message told the Owner "你的網格那邊用了幾條永豐連線我查不到（看不到那個 repo），裝上主機前我會再跟你確認。"; the Owner has not given that number yet.
extends: one-bot-per-strategy-dry-run-20261113
supersedes_in_part:
  - item 5 of "影響檢查" in one-bot-per-strategy-dry-run-20261113 ("行情經既有 Host Broker gateway 的唯讀命令")
  - the last bullet of "明確不包含" in one-bot-per-strategy-dry-run-20261113, only for the three host actions and the market data service named here
authority_effect: agent_host_actions_for_simulation_bots_and_one_read_only_market_data_service_only
investment_decision: false
risk_approval: false
execution_authorization: false
live_effect: none
---

# bot 上主機：指令單加「開、關、查 bot」，行情改由常駐的行情服務提供

## 背景

`2026-11-13-one-bot-per-strategy-dry-run.md` 決定每個策略一個 bot、本機模擬成交，並寫明「把 bot 裝上主機是部署，範圍外的步驟先問 Owner」。準備上主機時有兩件事要 Owner 決定。

第一件：開、關、查 bot 不在 Agent 的主機指令單（SSM Document `ai-quant-lab-agent-paper-ops`）裡。不加的話，每次開關 bot 都要 Owner 到主機貼指令。

第二件：原方案寫 bot「共用現有的行情讀取」（Host Broker gateway 的唯讀命令），查核後行不通：

1. gateway 每讀一次報價就重新登入永豐一次。[永豐的使用限制](https://sinotrade.github.io/zh/tutor/limit/)是同一個人最多 5 條連線、每天登入 1000 次，用量過高會暫停該身分的使用權，額度和 Owner 其他使用永豐的程式共用。一個 bot 持倉一天約讀 280 次，幾個 bot 同時持倉就會超過。
2. gateway 同時是現行 Paper 送單與停損的通道，一次只服務一個請求。bot 來排隊會拖慢 Paper，而 09:01 正是兩邊的 D1 同時要用的時間。
3. gateway 的行情命令要靠 Paper 當天建立的檔案才能用，Paper 關掉之後 bot 就讀不到行情。

## Owner 決定（2026-11-13）

### 一、指令單加三個動作

Agent 的主機指令單加 `bot-start`、`bot-stop`、`bot-status`。這是 `2026-11-12-paper-stage-agent-authority.md` 第一節第 7 項「要再加別的動作，先另提方案給 Owner 核准」所說的核准；那一項的其他條件（範本先合併進 `main`、先建 change set、只改到指令單才執行、逐項比對新舊指令單、只用管理員登入做這一件事、被擋下時不換路徑）全部照舊。和現行指令單相比，只能多出這三個動作與它們的兩行分派；`argument` 的規則、執行身分與程式路徑不變。

三個動作做什麼：

1. `bot-start <名稱>`：用主機現行的 Runtime 映像開一個 bot 的容器（已經有就換掉），設定檔是映像裡的 `strategies/bots/<名稱>.yaml`。開之前由映像自己的程式載入設定檔，`mode` 不是 `simulation`、或映像裡沒有這個 bot，就不開。它同時啟用並啟動行情服務。
2. `bot-stop <名稱>`：停掉並移除那個 bot 的容器，帳本留在主機。停掉的是最後一個 bot 時，行情服務一起停用。
3. `bot-status`：唯讀。列出每個 bot 的容器狀態、用的映像是不是現行那一版、帳本摘要，以及行情服務的狀態。

三個動作碰得到與碰不到的：

- 只碰 bot 自己的容器（`aiql-bot-<名稱>`）、bot 自己的資料夾（`/srv/aiql/bots/<名稱>`）與行情服務這一個 systemd 單元。
- bot 的容器沒有網路、沒有任何秘密、沒有 Host Broker gateway 的 socket。容器自己的檔案系統是唯讀的：它在主機上只寫得到自己的資料夾，Paper 的行情資料夾與行情服務的 socket 目錄只以唯讀掛載，其餘的寫入都留在容器自己的記憶體裡。它沒有送單、查帳或取消的路徑。
- 不取 Paper 的任何鎖，不讀寫 Recovery Gate、Paper 的 Context、Release 指標（只讀「現行映像是哪一個」）、Paper 容器與交易排程。bot 出錯是那個 bot 自己停下來，不會鎖住 Paper。
- bot 和 Paper 仍然共用兩樣隔不開的東西：同一台主機（處理器、記憶體、硬碟），以及同一個永豐身分的連線數與查詢額度。做法是設上限、讓 bot 先讓路：bot 的容器與行情服務各有記憶體上限與較低的處理器權重，主機記憶體不夠時排在 Paper 的交易程式與 gateway 之前被結束；永豐那一邊見第二節第 4 點與第 7 點。
- 主機有做到一半的換版或控制程式安裝時，`bot-start` 拒絕。這是動作開始時看一次，不是鎖：它不擋之後才開始的換版，換版也不等它。

符合上面的範圍時，Agent 自己開、關、查 bot，事後用一行回報，不用 Owner 貼指令。只開設定檔已經合併進 `main`、而且屬於 Owner 已核准上 dry run 的策略的 bot（`2026-11-13-one-bot-per-strategy-dry-run.md` 第 5 項：D1，再補其餘 6 個）；替新策略開 bot 照策略上架的規矩，這份決定不放寬。這一條是給 Agent 的規矩：程式只檢查映像裡有這個 bot 的設定檔、而且它是 `mode: simulation`，不知道哪個策略經過核准。

### 二、主機加一個唯讀的行情服務

1. 主機多一個常駐程式（systemd 單元 `aiql-bot-market.service`，程式是 Market Tool 的新命令 `market serve`）。一個行程持有一條永豐的唯讀行情連線，經 Unix socket 回答 bot 的三種固定請求：某商品某交割月份現在的報價、當天的開盤區間、服務自己的狀態。
2. 它不查帳戶、不訂閱成交回報、不下單，也沒有下單的程式路徑。它用的 Context 是 `workspace/context/bot-market-data-1.0.0.json`，只批准永豐正式行情的唯讀登入，沒有 `mode`、商品清單或任何交易欄位，不能拿來當 Paper 或 Live 的 Task Context。
3. 它不是 Host Broker gateway，也不經過 gateway：bot 碰不到 gateway 的 socket，現行 Paper 送單與停損的通道不會被 bot 佔用。
4. 對永豐的用量由服務自己限制：有 bot 問才登入，閒置 10 分鐘登出；一天最多登入 40 次（次數寫在主機，重啟不歸零）；登入失敗後先等 30 秒、連續失敗加倍到最長 10 分鐘；每分鐘最多受理 30 個要向永豐查的請求。開盤區間只查當天、結束時間只接受 08:46 到 09:15，同一個請求一天最多查 6 次、全部合計一天最多 12 次（這兩個次數記在記憶體，服務重啟後重新算）。沒有 bot 時服務是停用的，不佔連線。
5. 它用和 gateway 相同的主機帳號（`aiql-broker`）讀同兩個永豐金鑰檔（`/run/aiql-secrets`），只放進登入永豐的那一個行程的環境變數；服務自己不把它寫進檔案或 log（永豐 SDK 自己的 log 放在不掛進任何容器的 `/run/aiql-market-log`），也不進任何 bot 容器。金鑰的放置與更換照舊只有 Owner 能做。
6. 程式來自主機現行 Runtime 映像的那一份（和 gateway 同一個目錄）；換版時它自己結束、由 systemd 用新版重啟。每天台北 06:00（夜盤收盤後、日盤開盤前）也自己重啟一次。
7. 服務的 Context 沒有記下「Owner 其他使用永豐的程式同時佔幾條連線」之前，它不登入永豐，`bot-start` 也不開任何 bot。要登入，Context 的 `shioaji_connection_budget` 必須同時有那個數字與記錄 Owner 回覆的 Decision 路徑，而且那個數字加上現行 Paper 的 gateway 最多同時用的 2 條與行情服務的 1 條不超過永豐的 5 條（gateway 的兩條裡有一條登入的是永豐的模擬環境，它算不算在這 5 條裡還不確定，這裡當作算）。這份決定合併時兩個欄位都是空的。這一點是 Agent 為了守住下面「確認之前不開 bot」而加的程式檢查，不是 Owner 的原話；它只會讓 bot 開不起來，不放寬任何東西。

## 明確不包含

- 不開 Live，不授予任何實單或 Paper 權限，不改任何 Risk 上限。bot 的設定檔照舊只接受 `mode: simulation`；下單閘門另提方案。
- 不關、不改現行 Paper：它的容器、gateway、Context、Release、名單與排程都不動。關掉它照舊要等新 bot 跑滿 5 個交易日後另外問 Owner。
- 不是換版許可。第一次把這些程式裝上主機要換主機控制程式與 Runtime 映像（`upgrade-paired`），照 `2026-11-12-paper-stage-agent-authority.md` 第一節第 3 項的每一個條件辦（交易日 13:50 之後、一天一次等）；更新指令單照同一份的第一節第 7 項辦。
- 指令單不加其他動作。`install-host-broker`、`run-host-tool`、`refresh-secrets`、`start`、`stage-live` 與其餘永不進指令單的動作照舊。
- Agent 不讀任何秘密。行情服務讀金鑰是主機程式的行為，不經過 Agent。
- 不改 `rules/` 內綁定 SHA 的檔、現行 Paper 的策略名單與參數。

## 上主機之前還要做的

1. 向 Owner 確認他其他使用永豐的程式同時佔了幾條連線。加上行情服務的一條與現行 Paper 用的連線之後不得超過永豐的 5 條上限；確認之前不開 bot。Owner 回覆之後，另開 PR 把那個數字與記錄回覆的 Decision 寫進行情服務的 Context，隨下一次換版上主機（第二節第 7 點）。
2. 現行 Paper 的 D1 每天在讀開盤區間時失敗（原因在另一個工作查，2026-11-16 09:05 看主機紀錄）。行情服務用的是同一段程式，修好之前 D1 的 bot 也會每天記下「開盤區間讀不到」而不進場。

## 做法

- bot 只向行情服務要行情；讀不到就照 `2026-11-13-one-bot-per-strategy-dry-run.md` 第 3 項跳過那一分鐘並留紀錄。
- 每次換版後，`bot-status` 會顯示哪些 bot 還在用舊映像；用 `bot-start <名稱>` 把它換到新版。
- 為了換版或修問題而重開 bot 不用問。要讓某個 bot 停著超過一個交易日，先告訴 Owner（這一行是 Agent 自己加的約束，不是 Owner 的原話）。
- 主機上的實際行為（登入耗時、09:01 的判斷來不來得及、記憶體）在第一個交易日觀察之前一律記為 `not_observed`。

## 影響檢查

1. 權限、資金與 Live 邊界：Live 與入金不變；資金、口數與 Risk 上限不變。改變的是 Agent 的指令單多三個只管模擬 bot 的動作，以及主機多一個唯讀行情的常駐服務。
2. Risk、Broker、Execution、Reconciliation：現行程式不動。bot 與行情服務不呼叫 Risk、Broker Tool 或 gateway。Shioaji SDK 仍只在 `tools/broker/lib/session.py` 與 `tools/market/lib/sources.py` 載入；行情服務經後者登入，沒有新的 SDK 載入點。
3. Context、Policy、Strategy、CLI Contract：新增 Context `bot-market-data-1.0.0`；Market Tool 新增命令 `serve`（`tools/market/CLI.md`、`tools/REGISTRY.yaml`）；`bot` CLI 的行情來源改為行情服務（`tools/bot/CLI.md`）。策略版本與凍結的 Signal 設定不變。
4. 部署、排程、回滾與測試：主機控制包多一個單元檔，Runtime 映像多行情服務的啟動檔與 `tools/bot`；交易排程不變。行情服務、bot 與主機動作各有測試；主機控制面的修改回報前經 `safety-reviewer`。回滾見下。
5. 秘密、通知與資料安全：多一個讀永豐金鑰的主機程式，身分、路徑與方式和 gateway 相同（見第二節第 5 點）；bot 容器不掛任何秘密。沒有新的通知管道。永豐的連線與登入額度是和 Owner 其他程式共用的資源，由服務自己的上限保護，而且在 Context 記下 Owner 其他程式的連線數之前服務不登入（第二節第 7 點）。

## Rollback

Owner 說一句即可收回：`bot-stop` 每一個 bot（最後一個停掉時行情服務跟著停用），另開 PR 把三個動作從指令單範本移除並照第一節第 7 項更新指令單，把本檔 `status` 改為 `superseded`。現行 Paper 全程不受影響。

## 狀態

- 2026-11-13：`approved`。Owner 的兩次同意見 `decision_source`。本檔合併進 `main` 之後生效；主機上要等上面兩個步驟（換版、更新指令單）做完才有這三個動作與行情服務，而且要等 Owner 回覆連線數、Context 記下它並再換版之後才開得了 bot。
