---
decision_schema_version: 1
decision_id: paper-to-live-admission-20261031
date: 2026-10-31
owner: Repository Owner
status: approved
decision_source: On 2026-10-31 the Owner asked in the project thread "訂一下當策略在dry run跑到什麼程度能上live" and chose "寬鬆" (11:15 Taipei) on the card comparing three strictness levels of /mnt/project-files/plans/2026-10-31-paper-to-live-admission-draft.md; it takes effect when the Owner merges this file.
authority_effect: defines_live_recommendation_thresholds_only
investment_decision: false
risk_approval: false
execution_authorization: false
live_effect: none
---

# 策略在 Paper 跑到什麼程度可以提議 Live

## Owner 決定（2026-10-31）

`/live-readiness` 對每個策略各自檢查下表。全部「擋」的條件都過，才可以給該策略 `recommend_first_live`；任一不過就是 `continue_paper`（證據不夠）或 `insufficient_evidence`（有失敗或異常）。過關只是**可以提議**：第一次 Live、實際入金與 Live Context 照舊由 Owner 親自批准與執行，guard 照舊拒絕 Live promotion。

金額都是該策略在 Paper 帳本裡的 TMF 1 口已平倉紀錄、含成本。計畫虧損 = 每策略 TWD 4,000。

2026-11-06 修訂（見下方「2026-11-06 修訂」）：第 1 條由 ≥ 8 筆改為 ≥ 3 筆，第 3 條由「進場日 ≥ 90% 一致」改為「每日判斷比對」。

| # | 條件 | 門檻 | 擋？ |
| --- | --- | --- | --- |
| 1 | Paper 已平倉筆數（真的走完進場 → 出場） | ≥ 3 | 擋 |
| 1b | Paper 跑過的交易日（含沒出手的日子） | ≥ 20 | 擋 |
| 1c | 期間至少經過一次月結算日 | 要 | 擋 |
| 2 | Paper 總淨損益 | ≥ TWD −4,000（不虧超過 1 個計畫虧損） | 擋 |
| 3 | 每日判斷一致：Paper 每個交易日的判斷（進不進場、方向），跟用同期資料重跑回測的結果一致；沒出手的日子也比對 | 可比對的交易日 ≥ 20；排除有記錄外部原因的日子（Risk 拒絕如 `opposite_position_held`、安全鎖、資料中斷、主機遲到）後 100% 一致；程式錯誤造成的不一致要修好，修好後重新累積 20 日 | 擋 |
| 4 | 該策略 Paper 帳本最大回撤 | ≤ TWD 12,000（3 個計畫虧損） | 擋 |
| 4b | 單筆最大虧損 | ≤ TWD 5,000（計畫虧損 × 1.25，容許滑價） | 擋 |
| 5 | 錯單、重複送單、漏單、停損該觸發沒觸發、13:43 沒歸零、對帳不符未解 | 最近 20 個交易日 0 次，更早發生的已找到原因並修好 | 擋 |
| 5b | Risk 拒絕 | 每次都有正確原因 | 擋 |
| 5c | 在真實盤中以新鮮報價完成資料中斷、保護停損與 Risk 拒絕後安全退出的演練 | 要 | 擋 |
| 6 | 帳戶：權益 ≥ 最新 TMF 原始保證金 + 3 個計畫虧損；保證金使用率 ≤ Mandate 上限 | 要 | 擋 |
| 6b | 手續費證據 | 第一階段用每口單邊 TWD 40 保守上限代替；第一筆實盤成交後用對帳單補正式證據 | — |

只揭露、不擋：成本加倍後淨損益、拿掉最大一筆獲利後淨損益、平均每筆淨損益與回測同期的差距、最長連續虧損、PF、Sharpe、bootstrap、DSR、PBO。

## 理由

- 筆數與交易日：原為 8 筆（跟研究階段的散戶門檻同一把尺），2026-11-06 改為 3 筆，理由見下方修訂。交易日下限讓沒出手的日子也算運作證據，避免一週內連出幾筆就上；結算日至少一次，因為換月最容易出錯。
- 淨損益容許小虧：8 筆的損益雜訊很大，不虧超過一個計畫虧損就當作跟回測沒有矛盾。
- 訊號一致是 Paper 最有價值的證據：程式在真實時間順序下有沒有照凍結規則出手。2026-11-06 起沒出手的日子也比對。
- 單筆超過計畫虧損 1.25 倍代表停損沒守住，是安全問題不是運氣。
- 營運異常搬到實盤就是真錢，而且跟策略好壞無關。
- Paper 成交是模擬的，滑價與成交率證明不了實盤，由下面的回退條件兜底。
- 短期大賺不能跳過第 1、3、5 條。

## 2026-11-06 修訂：Paper 驗證程式，不驗證賺錢

Owner 2026-11-06 14:46（台北）在專案串問「dry run 幾乎不會有交易產生，是要測甚麼？」，14:59 在卡片「Paper 要改成驗證什麼，才能比較快轉小額實盤？」選「每天判斷都比對＋3 筆」。本修訂在 Owner 合併時生效。

- 原因：Paper 上 6 個策略都是條件式出手。以回測（約 2024-07～2026-10，TMF）估算每月約：D1 2.1（扣掉被多單擋的日子）、類股相對強弱 1.3、夜盤價格衝擊 1.3、B1 1.1、E1 1.0、T1 0.7 筆。≥ 8 筆要 4～11 個月，最快的 D1 約 2027-03。
- Paper 的模擬成交證明不了實盤滑價，8 筆也證明不了策略會賺；Paper 真正能證明的是程式在真實時間順序下照凍結規則判斷、下單、停損與歸零。這件事每個交易日都能比對，不必等成交。
- 3 筆是為了讓進場、出場（停損或時間到）與帳本至少完整走過幾次；賺不賺錢由研究門檻與下方 Live 回退條件（單策略虧 TWD 8,000、連虧 4 筆、滑價過大即退回 Paper）把關。
- 第 1b、1c、2、4、4b、5、5b、5c、6 條不變。
- 用目前頻率估計，D1 約 2026-12 底到 2027-01 可判斷；其他策略約 2～4 個月。
- 每日比對需要每個策略每日的判斷紀錄與同期資料重跑回測；FinMind sponsor 已停，重跑資料改用永豐歷史 K 棒與主機每日存的資料，資料來源不同造成的差異視為「資料中斷」類外部原因並逐日記錄。

## 第一次 Live 的範圍與回退

Owner 2026-10-31 11:37（台北）在卡片「多個策略過關時，Live 要怎麼加？」選「一次全上（每個 1 口）」。

- 同一次 Live Release 放進當時**全部**過關的策略，每個策略 TMF 1 口、計畫虧損 TWD 4,000，跟 Paper 一樣各自停損、各自記帳，帳戶只持淨部位。沒過關的策略留在 Paper。
- 帳戶 Live 上限：總口數 = 上 Live 的策略數 N；每日總計畫損失 = N × TWD 4,000，仍受「已驗證權益 ÷ 20」截斷，兩者取小；原始保證金合計不超過 Mandate 的保證金使用率上限。
- 放不下的策略（例如權益 TWD 200,000 時 ÷ 20 = TWD 10,000，只放得下 2 個）照過關順序排隊：營運異常最少者優先，平手看 Paper 已平倉筆數多者，再平手看回撤小者。權益增加或有策略退回 Paper 時，下一個 Live Release 依序補上。
- 以下任一發生，**該策略**立即退回 Paper（降低風險，不等任何規劃或審查）：
  - 該策略 Live 累計淨虧損達 TWD 8,000（2 個計畫虧損）。
  - 該策略連續虧損 4 筆。
  - 該策略前 5 筆起，實際平均滑價超過回測假設的 2 倍。
- 以下任一發生，**全部** Live 策略立即退回 Paper：
  - 任何一次錯單、重複送單、對帳不符或停損沒觸發（營運問題不分策略）。
  - 帳戶 Live 累計淨虧損達 N × TWD 8,000。
- 帳戶單日虧損達每日總計畫損失時，當日停止新單（Risk 照常強制）。
- 單一策略加到 2 口以上，或放寬「權益 ÷ 20」，另立 Decision。

## 到時候怎麼轉成 Live（操作流程）

這是預定流程，目前第 1 步的程式還不存在。標「你」的只能由 Owner 本人做；標「Claude」的 Claude 可以代做，但每一步做完會先回報再往下。

**事前（策略還在 Paper 時就可以先做）**

1. **Claude：補 Live 下單程式。** 現在 Broker Tool 只接受 Paper／模擬，Live 容器 `aiql-live` 只建立、從不啟動。要先用 `plan-change` 提方案、你核准、走 PR、你合併：Broker Tool 加正式環境下單（只有 TMF、1 口、帶停損），Live 用自己的 Context 與資料庫，跟 Paper 完全分開，並把上面的回退條件寫成 Runtime 自動執行的程式。
2. **你：向永豐開通正式 API 下單。** Shioaji 正式環境下單需要你在永豐簽 API 服務申請、完成他們要求的模擬測試，並下載憑證（CA 檔）與憑證密碼。這些只有你本人能辦。
3. **你：把憑證放上主機。** 跟現在 `SHIOAJI_API_KEY` 一樣，放進主機 root 專用的秘密目錄 `/etc/aiql/secrets`。到時候我會給你一步一步的指令，每步等你貼回結果；憑證內容不經過我、不進聊天、不進 Repo。

**策略過關後**

4. **Claude：跑 `/live-readiness`，產生建議。** 照本表填 Assessment，列出每條的實際值與證據，結論是「建議第一次 Live」才往下。
5. **你：看建議、決定要不要上。** 你在對話裡明確說要上，我才用 `strategy recommend-live` 把那個策略標成 `live_eligible`（先給你看 dry-run）。
6. **Claude 起草、你合併：Live Release PR。** 內容是 Live Context（哪些策略、每個 TMF 1 口、計畫虧損 4,000、帳戶上限、效期）、Mandate 把 `actual_live_deposit_approved` 改為 true 的新版本、回退條件。你合併就是核准。
7. **你：入金。** 依 Mandate 的帳戶規模轉帳到永豐期貨帳戶。我只能事後用唯讀查詢確認權益與保證金。
8. **你：在主機啟動 Live。** 第一次 Live 由你親自啟動（guard 擋 Claude 做這一步）。我會給你一步一步的指令，大致是：用 Paper 同一個映像重建 Live 容器、驗證憑證可登入、安裝 Live Context、啟動。每步等你貼回結果。

**上線後**

9. **同一台主機並行。** Paper 繼續跑其他策略（包括剛上 Live 的那個，作對照），Live 只跑過關且放得下的策略。兩邊不同容器、不同資料庫、不同 Context，互不影響。
10. **監看。** Dashboard 加一頁 Live（同一個網址）；Claude 每天收盤後用唯讀查詢對帳，回報 Live 損益、滑價、跟 Paper 同一策略的差距。
11. **退回 Paper。**
    - **自動**：碰到上面任一回退條件，Runtime 自己平倉、停止 Live 新單，Live 回到停止狀態，並發告警。不等任何人。
    - **手動**：你隨時可以在主機執行 `sudo aiql-agent-paper deactivate`（停止並平倉）。Claude 也可以在你說一聲後幫你降低風險或取消委託，這類動作不等任何規劃或審查。
    - 退回後要重新上 Live，從第 4 步重來。

## 取代

`rules/strategy-lifecycle.md` 與 `.claude/skills/live-readiness/SKILL.md` 原本「`live_eligible` 不設固定月份或交易數、由 Agent 綜合判斷」改為本表。`workspace/context/investment-mandate-2.0.2.yaml` 的 `live_readiness.fixed_minimum_*: null` 在下一版 Mandate 改成引用本檔；在那之前以本檔為準，本檔只會讓 Live 建議更嚴，不會更鬆。

## 不變

- Broker CLI 目前沒有正式下單能力；Live 下單路徑要另立方案（交易程式的大變更）。
- Mandate `actual_live_deposit_approved: false`；入金是 Owner 本人的事。
- Risk 拒絕不可覆寫；Live 預設關閉。
- `report live-readiness` 的確定性判定暫不程式化檢查本表數字；Agent 照表填 Assessment，Owner 檢視。跑過一次再決定要不要寫進工具。
