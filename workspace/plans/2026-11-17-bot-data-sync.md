# bot 自己抓資料：讓舊 Paper 可以關掉

目標：七個 bot 每天要讀的資料改由 bot 這一邊自己抓，不再靠舊 Paper。完成條件是主機上有一個交易日，資料全部由新的資料工作抓到、每個 bot 的判斷都讀得到；之後舊 Paper 停掉，下一個交易日每個 bot 仍然有判斷紀錄，而不是「資料沒到」。

決定書：`workspace/decisions/2026-11-17-bot-data-sync.md`（行情服務第四種請求、主機的定時資料工作）、`workspace/decisions/2026-11-17-old-paper-close-timing.md`（什麼時候問 Owner 關舊 Paper）。給 Owner 看的方案文件：https://claude.ai/artifact/SQvSgx2oujbY2yQmKhujYa 。上一層的方案：`workspace/plans/2026-11-13-one-bot-per-strategy.md`。

## 為什麼不能沿用舊 Paper 的抓法

- 公開資料（TX、TMF 日線，類股報酬指數，加權指數收盤）是舊 Paper 盤前在 Paper 容器裡用 `market data ensure／sync` 抓的（`internal/papercontrol/capability_market.go`）。Paper 容器停了就沒有人跑。
- 當天的 TX、TMF 日盤分鐘 K 棒（B1 的期現價差、夜盤價格衝擊的訊號）走 Host Broker gateway，而且要用 `agent-paper-market-context.json`：那個檔由 Runtime 用舊 Paper 的活動 Context 產生，`safe-close` 之後就沒有。bot 的行情服務有自己的 Context（`workspace/context/bot-market-data-1.0.0.json`），所以改由它讀。

## 做法

| 部分 | 內容 | 程式 |
| --- | --- | --- |
| 行情服務第四種請求 | `session-evidence`：TX 或 TMF 當天收完的日盤一分鐘 K 棒，近月與次月。同一條連線；只收當天、13:45 到 14:55、同一個請求一天最多問永豐 3 次、合計 6 次；問到就留在記憶體 | `tools/market/lib/service.py`、`tools/market/bin/market.py` |
| 主機的資料工作 | `aiql-agent-paper bot-data run`，由 `aiql-bot-data.timer` 在平日 07:40、07:50、08:00、14:02、14:12、14:22、14:32、15:12 執行。有 bot 才啟用、休市日不做、做過不重做 | `internal/papercontrol/bot_data.go`、`deploy/host/aiql-bot-data.*` |
| 公開資料 | 07:40 到 08:10：和舊 Paper 同一組指令，各在一個一次性的容器裡跑（有網路、只掛行情資料夾與 FinMind 金鑰檔） | 同上 |
| 兩份 K 棒 | 14:02 起向行情服務要；TX 存 `tx-basis-<日期>.json`（結算日不抓；舊 Paper 先抓到就只比對），TMF 存 `tmf-<日期>-bot-data.json` | 同上 |
| 看得到結果 | `bot-status` 多回報資料工作每樣資料當天與前一個工作日的結果、主機可用記憶體 | `internal/papercontrol/bots.go` |

bot 的程式、策略規則、訊號算法與資料夾位置都不改。

## 不做的事

- 不改舊 Paper 的程式與設定；並行期間它照常自己抓。它和 bot 讀同一個資料夾，資料工作寫的檔它也讀得到（決定書「影響檢查」第 6 點）。
- 不加新的資料來源；不動策略規則、口數、停損。
- 不更新 Agent 的主機指令單（資料工作由定時器執行）。
- Dashboard 的 bot 總表、bot 的 LINE 通知、移除舊 Paper 的程式、bot 專用的換版方式：另提。
- 不碰 Live。

## 怎麼確認

1. 測試在 session 內跑完才合併；動到主機控制程式與行情服務，合併前經 `safety-reviewer`。
2. 上主機後的第一個交易日：07:40 那一輪三樣公開資料都有結果；14:02 起兩份 K 棒都抓到，而且和舊 Paper 自己抓的內容雜湊一致。
3. 下一個交易日早上：B1 的判斷讀到前一天的價差，其他 bot 的判斷都不是「資料沒到」。
4. 在主機上看到之前是 `not_observed` 的：資料容器連得到 FinMind 與證交所；行情服務向永豐讀到整天的 K 棒；七個 bot 加上資料容器時主機的可用記憶體。

## 階段

| 階段 | 內容 | 狀態 |
| --- | --- | --- |
| 1 | 決定書、行情服務第四種請求、主機的資料工作、`bot-status`、文件與安全規則，測試與 `safety-reviewer` | 完成：PR #304，2026-11-17 合併；2026-11-18 換上主機 |
| 2 | 收盤後換版上主機，重新 `bot-start` 每個 bot（定時器這時才啟用） | 完成：Owner 選提早一天，2026-11-18 14:29～14:30 換上主機（release `paper-aws-20261118-botdata-037820e3`）；D1 的 bot 重開，S3、T1 的 bot 新開，資料工作的定時器 14:32 起啟用 |
| 3 | 主機上觀察（上面第 2、3 點）；同一段時間其餘六個 bot 開完 | 進行中：2026-11-18 開到 3 個；2026-11-19 開到 5 個（B1、夜盤價格衝擊），同日收盤後換上 `paper-aws-20261119-d1ticks-56f065ab`，五個 bot 重開；2026-11-20 收盤後換上 `paper-aws-20261120-taiex-723499ec`（加權指數收盤改抓整段，PR #309），五個 bot 重開並加開 E1、類股相對強弱，七個開齊。TX 兩份比對 2026-11-20 第一次是 `match`；七個 bot 加資料容器時的記憶體、B1 讀整段歷史的判斷（2026-11-23）還沒看到 |
| 4 | 回報 Owner，請他決定關舊 Paper；關的方式與關了之後怎麼換版那時一併問 | 未做 |

## 出問題怎麼退

資料工作只多寫資料檔。並行期間它出錯，舊 Paper 自己抓的那一份還在。要停掉它，Owner 在主機停用定時器（`sudo systemctl disable --now aiql-bot-data.timer`，下一次 `bot-start` 會再啟用）；永久拿掉要下一版的控制包停用定時器並移除兩個單元檔。bot 全部關著時它本來就不跑。行情服務的新請求沒有人問就不會動。舊 Paper 的程式與設定這次沒有改。
