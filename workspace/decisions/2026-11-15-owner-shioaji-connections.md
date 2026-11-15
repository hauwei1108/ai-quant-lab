---
decision_schema_version: 1
decision_id: owner-shioaji-connections-20261115
date: 2026-11-15
owner: Repository Owner
status: approved
decision_source: On 2026-11-15 at 09:52 Taipei the Owner chose "沒有別的,照開" on the decision card "確認:除了網格和台指期兩台主機,你還有別的程式會登入永豐 API 嗎?" in the project thread (the card was posted on 2026-11-14 at 03:31 Taipei); its stated consequence was "我記下主機以外只有網格、最多同時 2 條,加台指期 3 條剛好 5 條。最快下週一收盤後開第一個 bot;盤中別再另開會登入永豐 API 的程式。" and the other option was "有別的,或不確定" ("先不開 bot。電腦上開著 Shioaji Pro 桌面程式或自己跑的永豐 API 程式就算有,手機 App 和網頁下單不算;跟我說是哪個,我再算。"). The card recommended the first option and gave the reason "我讀了網格的程式:常駐 1 條,自動下單或對帳時短暫多 1 條。兩邊照設計跑不會超過 5 條,只是沒有餘裕。". The message posted with the card said "永豐連線數我讀網格的程式查到了（先前說查不到，其實讀得到）：網格主機最多同時 2 條，台指期主機開 bot 後最多 3 條，合計剛好是上限 5 條。". What the Owner stated is that nothing besides the grid host and this host logs in to the broker API; the count of 2 for the grid host is the Agent's reading of the grid repository, shown to the Owner on the card, not a number the Owner worked out.
extends: bot-host-actions-and-market-service-20261113
authority_effect: read_only_market_data_login_of_the_bot_market_service_enabled_by_the_recorded_connection_count_only
investment_decision: false
risk_approval: false
execution_authorization: false
live_effect: none
---

# 永豐連線數：Owner 確認主機以外只有網格，行情服務可以登入

## 背景

`2026-11-13-bot-host-actions-and-market-service.md` 第二節第 7 點規定：行情服務的 Context 沒有記下「Owner 其他使用永豐的程式同時佔幾條連線」與記錄 Owner 回覆的 Decision 之前，行情服務不登入永豐，`bot-start` 也不開任何 bot。永豐同一個人最多 5 條連線（[使用限制](https://sinotrade.github.io/zh/tutor/limit/)，2026-11-13 讀）。

那份決定寫的是網格那邊用了幾條查不到。2026-11-14 Agent 發現 Owner 的網格 repo（`hauwei1108/shioaji-pro-app-grid`）可以唯讀掛進 session，於是直接讀程式算出網格主機的連線數，再用決定卡問 Owner 剩下只有他知道的那一件事：除了這兩台主機，還有沒有別的程式會登入永豐 API。

## 連線怎麼算

| 哪裡 | 最多同時幾條 | 怎麼來的 |
| --- | --- | --- |
| 網格主機 | 2 | 常駐的 `grid-paper`（`paper_7729.py`，正式環境唯讀、訂閱報價）全天 1 條；`grid-live`（`live_7729.py`）每個指令登入、做事、登出，只由 LINE 程式（`line_bot_7729.py`）在同一把鎖下一次叫一個，短暫 1 條 |
| 台指期主機的 gateway | 2 | 留著的模擬環境快照 session 1 條（`deploy/host-broker/snapshot_worker.py`，閒置 120 秒結束）；當下那一個工具子程序 1 條（gateway 一次只服務一個請求） |
| 台指期主機的行情服務 | 1 | 有 bot 問才登入，閒置 10 分鐘登出 |
| 合計 | 5 | 等於永豐的上限，沒有餘裕 |

網格那一列的依據（2026-11-14 讀，只讀不改，沒有讀任何金鑰或 `.env`）：

- 整個 repo 會登入永豐的程式只有四支，在讀過的每個分支都一樣（`main` 0c7e317、`claude/project-thread-esw2ac` 947c9fc、`claude/project-thread-nntaia` 02df562、`claude/project-thread-1p66me` c5933fa）：`scripts/trend-grid/` 下的 `paper_7729.py`、`live_7729.py`、`probe_7729.py`、`fetch_kbars_7729.py`。
- 主機上常駐或定時的單元（`deploy/aws/install-*.sh`）：`grid-paper` 登入；`grid-linebot` 自己不登入，要登入的事都叫 `grid-live`；`grid-web`、`grid-ops-*`、`grid-watchdog`、`grid-snapshot` 都不登入。
- `grid-live` 被叫的時機（`line_bot_7729.py`）：全自動送單 `auto` 在平日 08:40 到 14:30、有單要送時最多每分鐘一次；`sync` 在 09:00 到 15:10、當天有未完成實單時每 2 分鐘一次（全自動時）；另外是 Owner 從 LINE 下的指令。背景檢查與 LINE 指令共用一把鎖，所以同一時間只有一個 `grid-live`。
- `probe_7729.py` 與 `fetch_kbars_7729.py` 沒有排程，要人手動執行。
- 主機快照分支 `host-snapshot`（4e34e7e，2026-11-13 15:55）顯示 `grid-paper`、`grid-linebot`、`grid-web`、`cloudflared` 在跑，實盤全自動是開的。

## Owner 決定（2026-11-15）

1. Owner 確認：除了網格主機與這台台指期主機，沒有別的程式會登入永豐 API。
2. 行情服務的 Context（`workspace/context/bot-market-data-1.0.0.json`）記下 `owner_other_programs: 2`，`owner_confirmation` 指向本檔。依 11/13 那份決定第二節第 7 點，行情服務因此可以登入永豐讀行情，`bot-start` 可以開 bot；那份決定的其餘條件全部照舊。
3. 合計剛好 5 條、沒有餘裕。Owner 在卡片上看過這一點與「盤中別再另開會登入永豐 API 的程式」之後選擇照開。

## 不在這個數字裡的登入

下面這些要人手動執行才會發生，每一個都會多登入一次。有 bot 在跑的平日 08:30 到 15:15 不要執行；Agent 需要請 Owner 執行時，約在這段時間以外：

- 網格主機上手動執行 `grid-live`、`probe_7729.py`、`fetch_kbars_7729.py`。
- 台指期主機上由 Owner 執行的 `run-host-tool` 歷史行情讀取：它是獨立的短期程式，不經 gateway，自己登入一次，最長 180 秒。
- Owner 自己電腦上任何用 API 金鑰登入永豐的程式，例如 Shioaji Pro 桌面程式。永豐的手機 App 與網頁下單不是 API 登入、不算，這是 Agent 的理解，官方頁面沒有明寫。

`validate-shioaji` 要求 Paper 暫停且閒置，那時 gateway 不佔連線，不另外限制。

取消、停損、降低部位、歸零、Snapshot、Reconcile 與緊急停止不受這一節限制，隨時可以執行。

## 沒有驗證與還不知道的

- 兩台主機登入的是不是同一個身分：沒有驗證（Agent 不讀金鑰），當作是。這樣假設比較保守。
- 模擬環境的登入算不算在 5 條裡：`UNKNOWN`，當作算。
- 超過 5 條時永豐擋掉哪一個登入、被擋的程式收到什麼：`UNKNOWN`，官方頁面沒有寫。
- 網格主機上實際安裝的是哪一版檔案：`not_observed`。看到的是 repo 各分支與主機快照；登入的地方在每個分支都相同。
- `grid-live` 指令被 LINE 程式逾時結束（120 或 200 秒）時，原來那條連線有沒有馬上關掉：`not_observed`。這台主機的 gateway 把逾時（150 秒）的工具子程序結束時也一樣。
- 行情服務真的登入永豐：`not_observed`，裝上主機後的第一個交易日觀察。

## 明確不包含

- 不是換版許可，也不是開 bot 的新權限：換版照 `2026-11-12-paper-stage-agent-authority.md` 第一節第 3 項，開哪些 bot 照 `2026-11-13-one-bot-per-strategy-dry-run.md` 與 `2026-11-13-bot-host-actions-and-market-service.md`。
- 不開 Live，不授予任何實單或 Paper 權限，不改任何 Risk 上限。
- 不動現行 Paper 與 gateway，不動網格的任何程式或設定。
- Agent 不讀任何金鑰。

## 做法

- 這個數字只在「主機以外只有網格，而且網格照上面讀到的方式登入」時成立。任何一邊要多一個會登入永豐的常駐或定時程式之前（包含網格那邊的修改與這台主機的新服務），先重新算、再問 Owner，並另立 Decision 取代本檔。這一條與上一節的時間限制是 Agent 自己加的約束，不是 Owner 的原話。
- 任何一邊登入永豐被拒、懷疑是連線滿了：第一個動作是 `bot-stop` 每一個 bot（最後一個停掉時行情服務登出並停用），再查原因。現行 Paper 的交易安全動作不等這個。
- 現行 Paper 關掉之後 gateway 沒有請求就不登入，合計剩 3 條。

## 影響檢查

1. 權限、資金與 Live 邊界：Live、入金、資金、口數與 Risk 上限都不變。改變的只有一件事：行情服務的唯讀行情登入從不放行變成放行，這是 11/13 那份決定已經核准、只等這個數字的那一步。
2. Risk、Broker、Execution、Reconciliation：程式不動。和現行 Paper 共用的是永豐同一個身分的連線數，照設計兩邊合計最多 5 條；現行 Paper 的 gateway 對登入失敗的處理不變。
3. Context、Policy、Strategy、CLI Contract：只改 `workspace/context/bot-market-data-1.0.0.json` 的 `shioaji_connection_budget` 兩個欄位。CLI、策略版本與 `rules/` 不變。
4. 部署、排程、回滾與測試：隨下一次換版上主機，換版之前主機上沒有任何變化。`tests/cloud/test_market_service_launcher.py` 檢查 Context 裡的數字一定和記錄它的 Decision 一起出現，並以真的 `market serve --check` 確認這一版放行登入；`--check` 不啟動服務、不登入。排程不變。回滾見下。
5. 秘密、通知與資料安全：不變。讀網格 repo 時沒有讀任何金鑰、`.env` 或主機上的設定檔。

## Rollback

- 馬上要讓出連線：`bot-stop` 每一個 bot，行情服務跟著登出並停用。
- 收回這個決定：另開 PR 把兩個欄位改回 `null`，並另立 Decision 寫明取代本檔，隨下一次換版生效；在那之前用上一條。

## 狀態

- 2026-11-15：`approved`。Owner 的選擇見 `decision_source`。本檔合併進 `main` 之後生效；主機上要等換版把這一版 Context 帶上去，行情服務才會放行登入。
