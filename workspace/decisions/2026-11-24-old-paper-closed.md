---
decision_schema_version: 1
decision_id: old-paper-closed-20261124
date: 2026-11-24
owner: Repository Owner
status: approved
decision_source: On 2026-11-23 at 10:53 Taipei the Paper host locked the old Paper (Recovery Gate, trading schedule disabled) after a broker query timed out while the account was flat, the third lock of that kind in four trading days. At 14:17 Taipei the Agent posted the decision card "要解鎖重開舊 Paper,還是就此關掉?" in the project thread. Its options were "就此關掉舊 Paper" ("我清掉鎖但不重開排程(complete-recovery),舊 Paper 停在今天。七個 bot 照跑,資料全由 bot 自己抓;之後換版每次先問你。") and "解鎖重開,繼續並行" ("照 11/18、11/19 的做法解鎖重開,明天起照跑;11/27 看過 B1 讀 bot 自己抓的資料,再請你點名關。"). The card recommended the first option with the reason "同一種空手鎖最近四個交易日第三次;bot 和資料工作已經接手,關掉後明天就能看到完全不靠舊 Paper 的一天。". On 2026-11-24 at 09:35 Taipei the Owner chose "就此關掉舊 Paper".
extends: old-paper-close-timing-20261117
authority_effect: no_new_authority_the_old_paper_trading_schedule_stays_off_and_every_release_is_asked_first
investment_decision: false
risk_approval: false
execution_authorization: false
live_effect: none
---

# 舊 Paper 就此關掉：清鎖、不重開排程，之後換版每次先問

## 背景

`2026-11-17-old-paper-close-timing.md` 決定：七個策略的 bot 開齊、bot 自己抓資料上主機，兩樣一起跑過一個交易日之後，再請 Owner 點名關舊 Paper（Paper 容器 `aiql-operational` 與它的每分鐘交易排程）。七個 bot 2026-11-20 開齊，資料工作 2026-11-18 上主機。

2026-11-23 10:53，舊 Paper 在 0 口、0 掛單時查永豐逾時，主機上鎖並停掉排程（`timeline 2026-11-23/control`：每分鐘檢查與 `close-day` 都是 `broker state unknown: host tool unavailable: context deadline exceeded`）。這是最近四個交易日第三次同一種鎖（另兩次是 11/18 12:47、11/19 10:03）。依 `2026-11-12-paper-stage-agent-authority.md`，第一節第 2 項還沒生效，解鎖要先問 Owner，所以 Agent 用決定卡問他要解鎖重開，還是就此關掉。

## Owner 決定（2026-11-24）

1. 舊 Paper 就此關掉：用 `complete-recovery` 清掉 2026-11-23 的鎖，不重開交易排程。舊 Paper 的最後一個交易日是 2026-11-23。
2. 七個 bot 照跑，bot 讀的資料全由資料工作抓（`2026-11-17-bot-data-sync.md`）。
3. 之後每一次換版都先問 Owner。`2026-11-12-paper-stage-agent-authority.md` 第一節第 3 項只適用於換版前 Paper 正在跑的時候；舊 Paper 停著，所以不適用。

## 執行結果（2026-11-24，經 GitHub 指令通道）

- 09:36:50 `complete-recovery`：`recovery_completed_paused`。`gate_present` false、`timers_enabled_active` false、0 口、0 掛單、沒有狀態不明的委託、`reconciled` true、`watchdog_started` true。
- 09:38:46 `status`：沒有鎖。`aiql-portfolio-paper-tick.timer` disabled／inactive，當天日盤的 `schedule_state` 是 `paused`。Paper 容器 running／healthy，Host Broker active，Live skeleton 沒有啟動。
- 09:40 `bot-status`：七個 bot 都 running、重啟 0 次、都在現行映像上。資料工作 2026-11-23 的六樣都是 `ok`，兩份 K 棒的 `source` 是 `bot_data`；2026-11-24 盤前的四樣也都是 `ok`。

## 關掉之後還在的

- Paper 容器、Host Broker gateway 與 watchdog 照常跑，所以 `status`、對帳、`safe-close`、`deactivate` 這些查詢與降低風險的路徑都還在。watchdog 的 heal 只在容器或 gateway 不健康時用同一個映像重啟它們，不開交易排程（`internal/papercontrol/heal.go`）。
- 舊 Paper 的程式不刪，Risk、Broker、Execution、對帳與緊急停止的程式照 `2026-11-17-old-paper-close-timing.md`「明確不包含」留給 Live 的下單閘門。資料庫與證據也都不動。
- Dashboard 不會再有新的交易判斷，因為 bot 的總表還沒做。LINE 通知也不含 bot。

## 做法（Agent 自己的做法，不是 Owner 的原話）

- 換版先問 Owner，Owner 點名那一次才換。換版用 `upgrade-paired`：舊 Paper 停著時，主機換完照樣保持暫停（`internal/papercontrol/deployment_upgrade.go`：`KeepPaused` 是「`paper_was_active` 不是 true」）。換完之後每個 bot 再 `bot-start` 一次，換到新映像。
- 不用一般的 `migrate-daily <release>` 換版，因為它會打開目標那一版的整組交易排程，等於重開舊 Paper。`2026-11-12-paper-stage-agent-authority.md` 第一節第 3 項也寫明不用換版把停著的 Paper 重新開起來。
- 舊 Paper 停著時用 `upgrade-paired` 換版，主機上還沒做過（`not_observed`）。換版途中主機照樣用新版重跑盤前的選策略（`rehearse-selector`），不通過就自己回到原版。
- 每天的查看改看 `bot-status`。`status` 只確認舊 Paper 仍然沒有鎖、排程關著、0 口。

## 明確不包含

- 不開 Live，不授予任何實單或 Paper 權限，不改任何 Risk 上限。
- 不改 `2026-11-12-paper-stage-agent-authority.md` 的任何一項。重開舊 Paper 的排程仍要 Owner 點名。
- 不停 Paper 容器、Host Broker gateway 或 watchdog，不刪程式、資料庫或證據。
- 不改 bot 的設定、每策略 1 口與計畫損失上限，不改資料工作的時間。

## 影響檢查

1. 權限、資金與 Live 邊界：沒有新權限。換版從「條件成立時 Agent 自己換」變成每次先問 Owner，只是收緊。
2. Risk、Broker、Execution、Reconciliation：程式不動。清鎖之前，`complete-recovery` 自己確認了 0 口、0 掛單、對帳成功。
3. Context、Policy、Strategy、CLI Contract：不變。B1 的 bot 要的 TX 13:30 價格，從此只由資料工作在 14:20 之後寫。2026-11-18 缺了那一天，所以它到 2026-11-26 都記 `basis_input_missing`，預計 2026-11-27 起照規則判斷（`not_observed`）。夜盤的 bot 從此只讀資料工作寫的 TMF 檔，資料工作 15:12 的比對都會是 `none`。
4. 部署、排程、回滾與測試：只停舊 Paper 的每分鐘交易排程，資料工作、行情服務與 bot 的排程都不變。這份決定不改程式，沒有測試要跑。
5. 秘密、通知與資料安全：不變。LINE 通知本來就沒有設定。

## Rollback

Owner 點名重開時，照 `2026-11-12-paper-stage-agent-authority.md` 第一節第 2 項還沒生效時的做法來做，時間在收盤後。先看當下的 `status`：沒有鎖、0 口、0 掛單、沒有狀態不明的委託。再用 `migrate-daily <現行 release>/paused-repair-<當天>` 重開現行那一版的排程，release 要和 `status` 顯示的完全相同。結果的 `image_digest` 和換之前不同時，立刻執行 `deactivate`，並告訴 Owner。

## 狀態

- 2026-11-24：`approved`。Owner 的選擇見 `decision_source`。第 1 項在 09:36 已經執行，見「執行結果」。第 3 項在本檔合併進 `main` 之前就照做。
