---
decision_schema_version: 1
decision_id: old-paper-close-timing-20261117
date: 2026-11-17
owner: Repository Owner
status: approved
decision_source: On 2026-11-17 at 15:41 Taipei the Owner wrote in the project chat "舊 Paper 應該不用了吧 照我的需求". At 15:49 the Agent answered in the project thread that it could not be closed that day (the bots read data only the old Paper fetches, and six strategies had no bot yet) and posted the decision card "決定舊 Paper 什麼時候關". At 17:01 Taipei the Owner chose "資料補好、bot 開齊就關" on that card; its stated consequence was "這週把其餘六個 bot 開完,同時做 bot 自己抓資料;兩樣在主機看過一個交易日就請你點頭關,不等並行 5 天。粗估最快 11/24。". The other options were "照原計畫並行到 12/2" ("一天加開一個 bot 到 11/25,七個並行 5 個交易日,12/2 收盤後再問你。舊 Paper 多跑一週多,新舊兩邊的判斷可以多對幾天。") and "現在就關" ("明天起 bot 沒有新資料,D1 和之後開的 bot 大多只會每天記「資料沒到、不進場」,dry run 等於停擺,要等資料同步做好(粗估一週)才恢復。"). The card recommended the first option and gave the reason "關舊 Paper 卡在 bot 還沒有自己的資料,不是卡在並行幾天。先補資料最快,dry run 也不會中斷。".
extends: one-bot-per-strategy-dry-run-20261113
supersedes_in_part:
  - item 5 of "Owner 決定" in one-bot-per-strategy-dry-run-20261113, only its "在新 bot 跑滿 5 個交易日之前" as the point at which the Owner is asked about the old Paper
  - the second bullet of "明確不包含" in one-bot-per-strategy-dry-run-20261113 ("關掉它要等新 bot 跑滿 5 個交易日後另外問 Owner")
  - the same sentence in the second bullet of "明確不包含" in bot-host-actions-and-market-service-20261113
authority_effect: no_change_to_paper_or_live_authority_stopping_the_old_paper_still_needs_the_owner_naming_that_time
investment_decision: false
risk_approval: false
execution_authorization: false
live_effect: none
---

# 舊 Paper 什麼時候關：資料補好、bot 開齊就問，不等並行 5 個交易日

## 背景

`2026-11-13-one-bot-per-strategy-dry-run.md` 決定現行 Paper（下稱舊 Paper）在新 bot 跑滿 5 個交易日之前照常運作，之後另外問 Owner 要不要關。2026-11-17 第一個 bot（D1）上主機後，Owner 問舊 Paper 是不是不用了。

當天關不了，卡在兩件事，都和並行幾天無關：

1. bot 每天讀的資料是舊 Paper 抓的（日線、類股指數、加權指數、14:00 的 TX 日盤 K 棒、15:00 的 TMF 日盤 K 棒）。舊 Paper 一停，bot 只會每天記「前一天資料沒到」而不進場。
2. 七個策略只有 D1 有 bot 在主機上，其餘六個只有舊 Paper 在跑。

## Owner 決定（2026-11-17）

1. 向 Owner 問「要不要關舊 Paper」的時間點，從「新 bot 跑滿 5 個交易日後」改成：下面兩樣都在主機上，而且一起看過一個交易日。
   - 其餘六個策略的 bot 都開了（這一週內開完）。
   - bot 自己抓資料已經上主機（`2026-11-17-bot-data-sync.md`）。
2. 這不是停 Paper 的同意。到時 Agent 先回報當下的狀態，Owner 在對話中點名那一次才關（`2026-11-12-paper-stage-agent-authority.md` 的「計畫性的停 Paper 只在 Owner 於對話中點名該次之後做」照舊）。用哪一個動作關、關了之後怎麼換版，那時一併請 Owner 決定。
3. 在那之前舊 Paper 照常運作，不再投入修改。

## 明確不包含

- 不是 `safe-close`、`deactivate`、`stop paper` 或任何停 Paper 動作的許可，也不改 `2026-11-12-paper-stage-agent-authority.md` 的任何一項。
- 不開 Live，不授予任何實單或 Paper 權限，不改任何 Risk 上限。
- 不刪舊 Paper 的 Risk、Broker、Execution、對帳與緊急停止程式；它們留給 Live 的下單閘門使用。
- `2026-11-13-one-bot-per-strategy-dry-run.md` 的其他各項照舊，包含 bot 只做本機模擬、每個策略 1 口與計畫損失上限。

## 做法（Agent 自己的做法，不是 Owner 的原話）

- 加開 bot：每個交易日收盤後加開，一次一個，中間用 `bot-status` 看前面的 bot 還在跑、重啟次數沒有增加才開下一個。主機的可用記憶體要等資料工作那一版上主機後 `bot-status` 才看得到；在那之前只能看重啟次數。有疑問就順延並告訴 Owner。
- 「一起看過一個交易日」要看到的：那一天七個 bot 都有判斷紀錄；資料工作那一天三樣公開資料與兩份 K 棒都有結果，K 棒和舊 Paper 自己抓的內容一致；沒有 bot 因為前一天的資料沒到而空手。沒看到就先修，舊 Paper 繼續跑，不去問 Owner。
- 關了之後，Dashboard 不會再有新東西（bot 的總表還沒做），LINE 通知不含 bot；這兩件已經告訴 Owner。

## 影響檢查

1. 權限、資金與 Live 邊界：不變。停 Paper 仍然只在 Owner 點名該次之後做。
2. Risk、Broker、Execution、Reconciliation：程式不動。
3. Context、Policy、Strategy、CLI Contract：不變。
4. 部署、排程、回滾與測試：這份決定本身不改任何程式、排程或主機狀態；它只改「什麼時候去問 Owner」。
5. 秘密、通知與資料安全：不變。

## Rollback

Owner 說一句即可回到原來的安排（並行滿 5 個交易日再問）：把本檔 `status` 改為 `superseded`。在 Owner 點名關之前，舊 Paper 一直照常運作，所以沒有要還原的主機狀態。

## 狀態

- 2026-11-17：`approved`。Owner 的選擇見 `decision_source`。本檔合併進 `main` 之後生效。
- 2026-11-24：Owner 點名關掉舊 Paper，用哪一個動作關、關了之後怎麼換版也一併決定了，見 `2026-11-24-old-paper-closed.md`。本檔要問 Owner 的事已經問完。
