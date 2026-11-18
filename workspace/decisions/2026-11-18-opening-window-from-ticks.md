---
decision_schema_version: 1
decision_id: opening-window-from-ticks-20261118
date: 2026-11-18
owner: Repository Owner
status: approved
decision_source: On 2026-11-18 at 09:20 Taipei the Owner chose "改用即時行情自己組 K 棒" on the decision card "選擇 D1 開盤 K 棒要怎麼取得" in the project thread (the other options were "先只量測不改" and "先把 D1 下架"). At 09:32 Taipei the Owner chose "照方案做" on the card "核准 D1 改用即時行情組 K 棒的方案嗎", posted together with the plan document https://claude.ai/artifact/FBV9BRAsjRJsiVwCFb2gvt; its stated consequence was "同意行情服務加「預約開盤區間」並在開盤前訂閱逐筆成交、舊 Paper 的 D1 不修。我開始寫，最快 11/20 09:01 用到。" and the other option was "先不要" ("不動程式。D1 維持每天讀不到開盤 K 棒、不會進場，等你另外決定。"). The card recommended the first option with the reason "永豐官方就建議盤中用訂閱、不要查歷史行情；連線數不變，做錯了停掉 D1 的 bot 就收回。". The message posted with the card said "規定上要你點頭的有兩點：行情服務多一種請求並在 08:35 到 09:02 固定連著；舊 Paper 裡的 D1 不修（它最快 11/24 關）。". The plan document's section "要你同意的兩點" read, first, "行情服務多一種請求，並在開盤前訂閱逐筆成交。…這次多的是「預約開盤區間」。連線數不變：還是行情服務那 1 條，台指期主機 3 條、網格 2 條，合計 5 條。訂閱走的是已經登入的那一條。差別只有一個：交易日 08:35 到 09:02 左右，這條連線會固定開著。原本的規則是有 bot 問才登入。訂閱的是市場行情，不是帳戶的成交回報。服務一樣不查帳、不下單。訂閱的資料不算進永豐的每日流量。" and, second, "舊 Paper 裡的 D1 不修。舊 Paper 每次讀行情都是另開一個程式、重新登入，沒辦法事先訂閱。…這段期間舊 Paper 的 D1 會繼續每天記讀不到，D1 的結果只看 bot。".
extends: bot-data-sync-20261117
supersedes_in_part:
  - the four requests of section 一 in bot-data-sync-20261117 (and the "三種固定請求" of section 二 item 1 in bot-host-actions-and-market-service-20261113 that it replaced), which become the five requests named here
  - "有 bot 問才登入，閒置 10 分鐘登出" and the opening-window query counts ("同一個請求一天最多查 6 次、全部合計一天最多 12 次") in section 二 item 4 of bot-host-actions-and-market-service-20261113, only as written under "Owner 決定" below
  - "不訂閱成交回報" in section 二 item 2 of bot-host-actions-and-market-service-20261113 is unchanged; this file adds that a watched contract's market trades are subscribed, which is a different thing
authority_effect: one_more_read_only_request_of_the_bot_market_service_and_a_market_trade_subscription_on_its_existing_session_before_the_day_open
investment_decision: false
risk_approval: false
execution_authorization: false
live_effect: none
---

# D1 的開盤區間：行情服務在開盤前訂閱逐筆成交，自己組 K 棒

## 背景

D1（`tmf-day-session-opening-weakness-short` 0.1.0）在 09:01 要當天 08:46 到 09:00 的 TX 一分鐘 K 棒。上線以來它沒有進過場：

- 舊 Paper 與 bot 都在 09:01 向永豐查當天的歷史 K 棒（`api.kbars`）。主機紀錄顯示 2026-11-12、11-13、11-16、11-18 這個查詢都等滿 30 秒逾時（`failure_stage=kbars_request`、`exception_type=shioajitimeouterror`）；同一個查詢在收盤後每天成功。開盤時為什麼逾時，原因 `UNKNOWN`。
- 11-18 D1 的 bot 第一次判斷，逾時之後行情服務把那條連線當成壞掉、暫停登入 30 秒，09:02 的重試也被擋（`market_login_backoff`）。
- 永豐的[使用限制](https://sinotrade.github.io/zh/tutor/limit/)（2026-11-18 讀）寫「盤中請勿輪詢歷史行情查詢」「盤中即時資料請使用行情訂閱（`api.subscribe()` 或 SSE 串流），訂閱推播不計入流量」；`api.subscribe()` 上限 200 個；連線是 `api.login()` 一次一條、同一人 5 條。
- 主機用的 Shioaji 1.7.7（拆開套件看過）有期貨逐筆成交的訂閱：`api.subscribe(contract, quote_type=Tick, version=v1)`，每一筆（`TickFOPv1`）帶成交時間、價、量與是否試撮（`simtrade`）。

行情服務只回答固定幾種請求、多一種要 Owner 決定（`2026-11-13-bot-host-actions-and-market-service.md`、`2026-11-17-bot-data-sync.md`）；它什麼時候登入、訂閱什麼也寫在那兩份裡。所以這次的改法要 Owner 點頭。

## Owner 決定（2026-11-18）

### 一、行情服務多回答一種請求：預約開盤區間

1. 新請求 `opening-window-watch`，欄位和 `opening-window` 相同（商品、交割月份、日期、`through`）。只接受當前台北日期，只在 08:30 到 08:44 之間受理；同一天最多同時預約 2 個區間，預約失敗一天最多再試到 12 次。
2. 收到預約時，服務在原本那一條連線上（沒登入就登入）訂閱那一個契約的逐筆成交。這是市場行情的訂閱，不是帳戶的委託與成交回報：登入時的 `subscribe_trade` 照舊是關的，服務照舊不查帳、不下單。
3. 訂閱不是另一條連線。這台主機仍然最多 3 條（gateway 2、行情服務 1），加上網格的 2 條合計 5 條，`2026-11-15-owner-shioaji-connections.md` 的數字不變。
4. 改變的是連線開著的時間：有預約的交易日，從預約那一刻（D1 的 bot 是 08:35）到區間最後一根之後 2 分鐘（`through` 是 09:00 時到 09:02），這條連線不做閒置登出。收到區間結束之後的第一筆成交就退訂（一直沒收到則在區間結束後 60 秒），之後回到「閒置 10 分鐘登出」。

### 二、開盤區間由逐筆成交組出，不再向永豐查歷史 K 棒

1. 服務把 08:45:00 起的每一筆成交歸到「下一個整分鐘」結束的那一根（08:45:00 到 08:45:59 是標 08:46 的那一根），和永豐一分鐘 K 棒、研究用分鐘資料同一種標法。試撮、08:45 以前、以及區間最後一個標記時間（含）以後的成交都不算。
2. `opening-window` 請求改由這些 K 棒回答：格式和原本相同，另外帶 `bars_basis: realtime_trades`、`trade_count`。行情服務的這條路不再呼叫 `api.kbars`，原本「同一個請求一天最多查 6 次、合計 12 次」的次數隨之拿掉。
3. 沒有 K 棒就是沒有：沒在開盤前預約（`opening_window_not_watched`）、訂閱來不及在開盤前 30 秒完成（`opening_window_watch_late`）、在確認區間內的成交都到齊以前連線結束、SDK 回報斷線或重新連線、收到讀不懂的成交、連續超過 30 秒沒有成交、區間內的成交比區間後的成交晚到（`opening_window_watch_lost`）、沒收到區間結束之後的成交所以無法確認到齊（`opening_window_end_not_seen`）、某一分鐘沒有成交（`opening_window_bar_missing`），都拒絕，D1 當天空手並記下原因。不退回歷史 K 棒查詢，也不用別的資料補。服務在收的期間重啟（每天 06:00、換版、當機）同樣是那一天沒有。
4. Market Tool 的 CLI 指令 `market opening-window`（一次登入、一次 `api.kbars`）不變；它現在只剩舊 Paper 在用。

### 三、每天收盤後和永豐自己的 K 棒比對

行情服務收到同一天、同一商品、同一月份的日盤 K 棒（`session-evidence`，bot 的資料工作收盤後本來就會問 TX）時，把其中 08:46 到 `through` 的幾根和早上自己組的比對，只比價格（開高低收）。結果放在 `status`，Agent 的 `bot-status` 也看得到：`opening_window_watch`（`none`／`collecting`／`complete`／`incomplete`／`lost`）、`opening_window_check`（`not_compared`／`match`／`mismatch`）、不一致的根數，以及訊號用的兩個價（第一根開盤、最後一根收盤）是否一致。沒有東西可比（資料工作那天沒抓 TX，例如結算日；月份不同；服務重啟過）記 `not_compared`，不記成不一致。只顯示固定的字與根數，不顯示價格。

### 四、舊 Paper 的 D1 不修

舊 Paper 每次讀行情都是 gateway 另開一個程式、登入一次，沒辦法在開盤前訂閱。它預計在七個 bot 與資料工作一起看過之後關掉（`2026-11-17-old-paper-close-timing.md`），這段期間它的 D1 繼續每天記 `opening_window_unavailable`，D1 的結果只看 bot。

### 五、策略版本不變

D1 的規則、參數、進出場時間、口數與停損都不變，沒有新的 Strategy Version。訊號仍是「09:00 那根的收盤低於 08:46 那根的開盤」，訊號程式（`backtest signal`）與它對開盤區間檔的檢查都沒有改。凍結的策略檔 `strategies/library/tmf-day-session-opening-weakness-short/0.1.0.yaml` 在訊號規則後面有一句括號「Shioaji kbars read only at 09:01 in Paper」，描述的是 Paper 當時取得 K 棒的方式，現在對 bot 不再成立；那個檔是已登錄的版本，不改。「取得方式改變不算規則改變、所以不出新版本」是 Agent 的判斷，Owner 在方案文件的「不做的事」看過這一點後核准了整份方案。

## 明確不包含

- 不開 Live，不授予任何實單或 Paper 權限，不改任何 Risk 上限。
- 不增加永豐連線，不新增會登入永豐的程式或排程。
- 不改 Risk、Broker、Execution、Reconciliation 與舊 Paper 的程式、Context、Release、名單與排程。
- 不替其他策略換資料來源；只有 `opening_weakness` 這個外掛會預約。
- 不查 09:01 的歷史 K 棒查詢為什麼逾時。
- 不是換版許可。裝上主機照 `2026-11-12-paper-stage-agent-authority.md` 第一節第 3 項的每一個條件辦。
- 行情服務的 Context（`workspace/context/bot-market-data-1.0.0.json`）不改：它批准的是永豐正式行情的唯讀登入，訂閱市場成交在這個範圍內；`subscribe_trade` 仍是 `false`。

## 做法

- D1 的 bot 在交易日 08:35 到 08:43 每分鐘送一次預約（bot 每分鐘重新載入、不記得上一分鐘，服務記得；重複的預約從記憶體回答，不再問永豐），09:01 照舊要開盤區間。預約不寫帳本，不是判斷。
- 上主機之前不知道、第一個交易日觀察之前記為 `not_observed` 的三件事：這台主機在開盤那 15 分鐘收不收得到完整的逐筆成交；自己組的 K 棒和永豐的是否每一根相同；開盤前登入失敗多常發生。
- 「Owner 決定」第二節第 3 點列的拒絕條件裡，Owner 核准的是「沒組齊就當天空手、不退回舊查詢」；具體的門檻是 Agent 在安全檢查後加的、都只會讓服務更常拒絕：訂閱要在開盤前 30 秒完成、連續 30 秒沒有成交就不可信、要收到區間結束之後的成交才算到齊（之後再留 5 秒）、區間內的成交晚到就不可信、SDK 回報重新連線也算斷線。數字寫在 `tools/market/lib/service.py` 的常數與 `tools/market/CLI.md`。
- 還沒有辦法證明的一點：訂閱的呼叫回來不代表推送真的通了。開盤區間的回應帶 `pushes_before_open`（開盤前收到幾筆推送）當證據，目前不拿它擋回答；主機上看過幾天、確定開盤前一定有試撮推送後，再決定要不要改成「沒有就拒絕」。在那之前靠收盤後的比對發現。
- 比對出現 `mismatch` 時，Agent 先 `bot-stop d1-opening-weakness` 再告訴 Owner 差在哪裡（模擬成交，沒有部位要處理）。這一行是 Agent 自己加的約束，不是 Owner 的原話。

## 影響檢查

1. 權限、資金與 Live 邊界：都不變。改變的是行情服務多一種唯讀請求，以及它在有預約的交易日開盤前後約半小時固定連著。
2. Risk、Broker、Execution、Reconciliation：現行程式不動。Shioaji SDK 的載入點不變（`tools/broker/lib/session.py`、`tools/market/lib/sources.py`）；訂閱寫在後者，沒有下單、查帳或訂閱成交回報的呼叫。
3. Context、Policy、Strategy、CLI Contract：Market Tool 的 `serve` 多一種請求、`opening-window` 請求的資料來源改變、`status` 多四個欄位（`tools/market/CLI.md`、`tools/REGISTRY.yaml`）；`bot` 的行情介面多「預約」（`tools/bot/CLI.md`）。Context、策略版本與凍結的 Signal 設定不變。
4. 部署、排程、回滾與測試：沒有新的單元檔、排程或指令單動作；`bot-status` 多顯示四個欄位（`internal/papercontrol/bots.go`，回報前經 `safety-reviewer`）。行情服務、bot 與主機輸出各有測試。
5. 秘密、通知與資料安全：金鑰的讀者不變，沒有新的通知管道。永豐的額度：歷史查詢每天少最多 12 次；訂閱 1 個（上限 200），推播不計入流量。

## Rollback

- 馬上停：`bot-stop d1-opening-weakness`。沒有 bot 送預約，行情服務就不訂閱、不提早登入，行為回到這次之前（只是 `opening-window` 請求會回 `opening_window_not_watched`）。
- 永久收回：另開 PR 退回這次的程式並另立 Decision 寫明取代本檔，隨下一次換版生效。其他 bot 與舊 Paper 不受影響。

## 狀態

- 2026-11-18：`approved`。Owner 的兩次選擇見 `decision_source`。本檔合併進 `main` 之後生效；主機上要等換版把新的映像帶上去，並重新 `bot-start` D1 的 bot。
