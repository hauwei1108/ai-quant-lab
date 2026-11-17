---
decision_schema_version: 1
decision_id: bot-data-sync-20261117
date: 2026-11-17
owner: Repository Owner
status: approved
decision_source: On 2026-11-17 at 16:58 Taipei the Owner chose "照方案做" on the decision card "核准 bot 自己抓資料的方案嗎" in the project thread (posted at 16:03 Taipei together with the plan document https://claude.ai/artifact/SQvSgx2oujbY2yQmKhujYa); its stated consequence was "同意行情服務加第四種請求、主機加定時的資料工作(會讀 FinMind 金鑰檔)。我開始寫,最快 11/19 收盤後換版上主機。" and the other option was "先不要" ("這個方案先不做。bot 繼續讀舊 Paper 抓的資料,舊 Paper 就還不能關,其他照原來的安排。"). The card recommended the first option and gave the reason "不管舊 Paper 哪一天關,bot 都得先有自己的資料;早點做,關的日期才不會被它卡住。". The message posted with the card said "要做的是行情服務多一種請求、主機多一個定時的資料工作，舊 Paper 不改。其中兩點規定上要你點頭（文件的「要你決定的兩點」），我都建議同意。". The plan document's section "要你決定的兩點" read, first, "行情服務加第四種請求。11/13 的決定寫明只准三種，多一種要你同意。同意的話，B1 和夜盤兩個策略在舊 Paper 關掉後照常有資料；不同意的話，這兩個策略就得等舊 Paper 留著。永豐的連線數不變，仍然是這台主機 3 條、網格 2 條，合計 5 條。" and, second, "主機多一個定時工作，它用一個可以上網的容器抓公開資料，會讀 FinMind 的金鑰檔。抓日線要連 FinMind，所以它要讀那一個檔，和舊 Paper 現在的做法一樣；永豐的金鑰它讀不到。金鑰的內容我不會看，也不會出現在任何紀錄裡。排程是平日 07:40 起與 14:00 起各跑幾次，不動舊 Paper 的排程。". Its section "要做的事" said of the new request "用的是同一條永豐連線，不會多一條；一樣只讀、不能下單；只在收盤後讀當天的，一天有次數上限。" and of the job "沒抓到會隔幾分鐘再試，當天抓過就不重抓，休市日不做事，有 bot 開著才會跑。它只寫資料檔，不碰舊 Paper 的鎖、排程與帳本，也沒有下單的路。".
extends: bot-host-actions-and-market-service-20261113
supersedes_in_part:
  - the "三種固定請求" of section 二 item 1 in bot-host-actions-and-market-service-20261113, which becomes the four requests named here
  - "交易排程不變" in item 4 of "影響檢查" in bot-host-actions-and-market-service-20261113, only for the one data timer named here (the trading timers stay unchanged)
authority_effect: one_more_read_only_request_of_the_bot_market_service_and_one_scheduled_host_data_job_with_a_network_container_that_reads_the_finmind_token_only
investment_decision: false
risk_approval: false
execution_authorization: false
live_effect: none
---

# bot 自己抓資料：行情服務第四種請求、主機的定時資料工作

## 背景

bot 自己不抓資料。它把舊 Paper 的行情資料夾（`/srv/aiql/paper/workspace/data/market`）掛成唯讀，裡面每天的新資料都是舊 Paper 的流程順手抓的：

| 資料 | 哪些 bot 要用 | 舊 Paper 什麼時候抓 | 程式 |
| --- | --- | --- | --- |
| TX、TMF 日線 | D1、S3、T1、類股、夜盤 | 盤前（08:15） | `internal/papercontrol/capability_market.go` 的 `syncMarketRoot` |
| 類股報酬指數 | 類股 | 盤前 | 同上 |
| 加權指數收盤 | B1 | 盤前 | 同上 |
| 當天 TX 日盤分鐘 K 棒 | B1（期現價差） | 14:00 | `capability_basis.go`，走 gateway |
| 當天 TMF 日盤分鐘 K 棒 | 夜盤 | 15:00 | `capability_night.go`，走 gateway |

舊 Paper 一停，這些都不再更新，bot 只會每天記「前一天資料沒到」而不進場。後兩樣不能只是把排程搬出來：它們走的是舊 Paper 下單用的 gateway，而且要用舊 Paper 當天活動 Context 產生的檔才能讀，舊 Paper 停了那條路就不通。所以改由 bot 自己的行情服務讀。

`2026-11-13-bot-host-actions-and-market-service.md` 寫明行情服務只回答三種固定請求；多一種、主機多一個排程、FinMind 金鑰多一個讀者，都是 Owner 決定的事（`rules/decision-change-control.md`）。

## Owner 決定（2026-11-17）

### 一、行情服務多回答一種請求

1. 行情服務（`aiql-bot-market.service`，`market serve`）多回答一種請求 `session-evidence`：某個商品（TX 或 TMF）當天收完的日盤一分鐘 K 棒，請求寫明近月與次月兩個交割月份。答案就是 Market Tool `session-evidence` 指令的結果；服務不寫任何檔。連同原有的報價、當天開盤區間、服務狀態，一共四種。
2. 它用的是服務原有的那一條唯讀行情連線：不多一次登入的身分、不多一條連線，`2026-11-15-owner-shioaji-connections.md` 的算法與合計 5 條不變。不查帳戶、不訂閱成交回報、沒有下單的程式路徑。
3. 服務自己的限制：只接受當天的日期；只在台北時間 13:45（日盤收盤）到 14:55 之間受理，夜盤 15:00 開盤前把服務讓出來給報價；同一個請求一天最多向永豐問 3 次、全部合計一天最多 6 次（每一次是近月、次月各一個 K 棒查詢，不在服務裡重試）；問到的結果當天留在記憶體，同一個請求再來不再問永豐。這兩個次數記在記憶體，服務重啟後重新算，和開盤區間相同。
4. 服務的 Context（`workspace/context/bot-market-data-1.0.0.json`）不變：它批准的是永豐正式行情的唯讀登入，不列舉請求。服務回答哪些請求寫死在程式（`tools/market/lib/service.py` 的 `REQUEST_FIELDS`）；再多一種照舊要 Owner 決定。

### 二、主機多一個定時的資料工作

1. 主機多一個 systemd 定時器 `aiql-bot-data.timer`，執行 `aiql-agent-paper bot-data run`。台北時間平日 07:40、07:50、08:00，以及 14:02、14:12、14:22、14:32、15:12。有 bot 開著才啟用（`bot-start` 時啟用，最後一個 bot `bot-stop` 時停用）；休市日不做事；當天已經做好的不重做。它不在 Agent 的主機指令單裡，這次不更新指令單。
2. 07:40 到 08:10 之間抓公開資料：TMF 與 TX 日線（`market data ensure`）、類股報酬指數（`market data sync --source twse`）、加權指數收盤（`market data sync --source finmind --dataset taiex-price-index`）。指令、參數與來源和舊 Paper 盤前那一組相同。每個指令在一個一次性的容器裡跑：主機現行的 Runtime 映像、有網路、只掛兩樣東西，Paper 的行情資料夾（可寫）與 FinMind 金鑰檔（唯讀，`/run/aiql-secrets/FINMIND_TOKEN`，和 Paper 容器同一種掛法）。它沒有永豐金鑰，沒有 gateway 與行情服務的 socket，沒有任何 bot 的帳本，檔案系統唯讀，記憶體與處理器有上限，主機資源不夠時排在 Paper 之前被結束。08:10 之後不再抓，把時間讓給舊 Paper 08:15 自己的同步。
3. 14:02 起向行情服務要 TX 與 TMF 當天的日盤 K 棒，由主機控制程式寫進行情資料夾的 `session-evidence/`：
   - TX 存成 `tx-basis-<日期>.json`，就是 B1 的訊號程式讀的檔名。近月最後交易日當天不抓，和舊 Paper 相同。舊 Paper 還在跑的期間，這一份由舊 Paper 14:00 先抓，資料工作只把自己讀到的和它比對內容雜湊、不覆寫；14:20 之後還沒有可用的檔才自己寫。
   - TMF 存成 `tmf-<日期>-bot-data.json`。夜盤 bot 取當天最新的一份可用的檔，舊 Paper 自己 15:00 抓的 `tmf-<日期>-<release>.json` 不受影響。15:12 那一次只比對這兩份檔的內容雜湊，不問永豐。
4. 交割月份照官方休市表算（月結算日是當月第三個週三、休市順延；結算日當天起近月是下一個月份），和 bot 自己的規則相同。休市表讀主機現行映像裡的那一份。
5. 每樣資料當天的結果與原因碼寫在主機狀態目錄的一個小檔；`bot-status` 會顯示它，另外顯示主機可用記憶體。
6. 它碰得到與碰不到的：只寫 Paper 的行情資料夾與自己的狀態檔。不取 Paper 的任何鎖（用自己的 `bot-data.lock`），不讀寫 Recovery Gate、Paper 的 Context、Release 指標（只讀「現行映像是哪一個」）、Paper 容器、bot 的容器（只問 docker 主機上有沒有 bot，和 `bot-stop` 同一個查法；不進去、不改）與交易排程。主機有做到一半的換版或控制程式安裝時不做事。它沒有送單、查帳或取消的路徑。任何一步失敗只留下一個原因碼，等下一次定時再做，不重試到底，也不發告警。

## 明確不包含

- 不關舊 Paper，也不改它的程式與設定：它的容器、gateway、Context、Release、名單、鎖、帳本與排程都不動，並行期間照常自己抓資料。它讀的行情資料夾和 bot 是同一個，所以資料工作寫進去的檔它也讀得到（「影響檢查」第 6 點）。什麼時候關見 `2026-11-17-old-paper-close-timing.md`；關的那一次仍要 Owner 當次點名。
- 不開 Live，不授予任何實單或 Paper 權限，不改任何 Risk 上限。bot 的設定檔照舊只接受 `mode: simulation`。
- 不是換版許可。把這些程式裝上主機照 `2026-11-12-paper-stage-agent-authority.md` 第一節第 3 項的每一個條件辦。
- 不加新的資料來源，不改策略規則、訊號算法、口數與停損；bot 的程式不改，行情資料夾的位置不變。
- 指令單不加動作。Agent 不讀任何秘密：資料容器讀 FinMind 金鑰是主機程式的行為，不經過 Agent，內容不進任何紀錄。
- Dashboard 的 bot 總表、bot 的 LINE 通知、移除舊 Paper 的程式、bot 專用的換版方式，都不在這次裡，要做時另提。

## 做法

- 並行期間兩邊抓的是同一批資料、寫同一個資料夾。兩份日線（`market data ensure`）：資料夾裡已經有驗證過的那一天，後到的就不再向 FinMind 抓。類股報酬指數與加權指數收盤（`market data sync`）：兩邊各抓一次、各寫一份快照。K 棒照第二節第 3 點。
- 主機上才看得到的兩件事，在第一個交易日觀察之前記為 `not_observed`：資料容器真的連得到 FinMind 與證交所、行情服務真的向永豐讀到整天的 K 棒。
- 有 bot 在跑的時段不手動跑會登入永豐的程式（`2026-11-15-owner-shioaji-connections.md`）照舊；資料工作自己不登入永豐。

## 影響檢查

1. 權限、資金與 Live 邊界：Live、入金、資金、口數與 Risk 上限都不變。改變的是行情服務多一種唯讀請求，以及主機多一個只寫資料檔的定時工作。
2. Risk、Broker、Execution、Reconciliation：現行程式不動。資料工作與新請求不呼叫 Risk、Broker Tool 或 gateway。Shioaji SDK 的載入點不變（`tools/broker/lib/session.py`、`tools/market/lib/sources.py`）。
3. Context、Policy、Strategy、CLI Contract：Market Tool 的 `serve` 多回答一種請求，`session-evidence` 指令的結果可以不寫檔直接交給服務（`tools/market/CLI.md`、`tools/REGISTRY.yaml`）。Context、策略版本與凍結的 Signal 設定不變。`rules/security.md` 補上 FinMind 金鑰的這個讀者。
4. 部署、排程、回滾與測試：主機控制包多兩個單元檔與一個動作 `bot-data`；新增的排程只有第二節第 1 點那一個定時器，交易排程不變。行情服務、資料工作與單元檔各有測試；主機控制面的修改回報前經 `safety-reviewer`。回滾見下。
5. 秘密、通知與資料安全：FinMind 金鑰多一個讀者（資料容器，唯讀掛載，只在那個容器的行程環境裡）；永豐金鑰的讀者不變。沒有新的通知管道。永豐的查詢額度：收盤後每天最多多 12 個 K 棒查詢。行情服務閒置十分鐘就登出，所以資料工作的請求會讓它重新登入：平常一天一到兩次；硬上限是服務自己的，這種請求一天最多向永豐問 6 次、每次最多登入一次（同一個身分、同一條連線，算在服務自己一天 40 次的登入上限裡）。
6. 舊 Paper 讀到的資料：並行期間舊 Paper 的程式沒有變，但它和 bot 讀同一個資料夾，有兩處會用到資料工作寫的東西。一是日線：資料工作 07:40 抓到之後，舊 Paper 08:15 的 `market data ensure` 用的就是那一份，不再自己向 FinMind 抓。那一份通常來自 FinMind；FinMind 在 07:40 沒有資料或連不上時，同一個指令會改抓期交所的備援，舊 Paper 08:15 看到的就是備援的那一份，不會再試 FinMind（沒有資料工作時，它 08:15 會先試 FinMind）。多常發生沒有觀察過。二是 `tx-basis-<日期>.json`：舊 Paper 的 B1 讀資料夾裡每一份這個檔名的可用檔，所以它自己 14:00 沒抓到、由資料工作在 14:20 之後寫的那一天，從隔天早上起它讀得到那一天的 TX 13:30 價格，B1 可以照規則判斷；沒有資料工作時，它從那個早上起連續六個交易日會記缺資料而不進場（B1 的訊號要前五個交易日的價差當基準）。受影響的只有舊 Paper 的模擬判斷與模擬單，口數、Risk 與上限照舊。舊 Paper 的證據只記檔案的路徑與雜湊，看不出檔是誰寫的；資料工作的狀態檔裡那一天 `tx_bars` 的 `source` 是 `bot_data` 時，就是資料工作寫的。

## Rollback

- 馬上停：`bot-stop` 每一個 bot，最後一個停掉時資料工作的定時器跟著停用。
- 只停資料工作、bot 留著：Owner 在主機執行 `sudo systemctl disable --now aiql-bot-data.timer`（下一次 `bot-start` 會再啟用它）。要永久拿掉就另開 PR，那一版的控制包要停用定時器並移除兩個單元檔，隨下一次換版生效。並行期間它出錯不影響 bot，舊 Paper 自己抓的那一份還在。
- 收回第四種請求：另開 PR 把它從 `REQUEST_FIELDS` 拿掉並另立 Decision 寫明取代本檔。沒有人問的時候它不會動。
- 舊 Paper 的程式與設定這次沒有改，它那一邊沒有要退的東西。資料工作停掉之後，它讀到的新資料又只有自己抓的（「影響檢查」第 6 點）；已經寫進資料夾的檔留著，和舊 Paper 自己抓的是同一種檔。

## 狀態

- 2026-11-17：`approved`。Owner 的選擇見 `decision_source`。本檔合併進 `main` 之後生效；主機上要等換版把新的控制包與映像帶上去，而且要重新 `bot-start` 每一個 bot，定時器才會啟用。
