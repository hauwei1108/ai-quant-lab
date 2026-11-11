# 讓換策略變便宜、讓錯誤看得到

寫於 2026-11-09。Owner 當天指示：「改動太快就要設計成新策略加進去是好相容的」、「要明確有 log 的紀錄設計」、「我們會很常動態換策略，不能每次一換就是一個大工程然後錯誤又多」。本檔是方案，Owner 回覆同意後才動手；程式都走 PR。

## 現況為什麼貴、為什麼看不到錯

過去十天換了七版，每版加一個策略。S3 那次的 WIP commit 動了 17 個檔案，包括 `CLAUDE.md`、`rules/README.md`、`.gitattributes`、policy 版本 1.6.0 → 1.7.0、`daily_release.py` 的上限數字。原因有四個，每個都是架構問題，不是單一 bug：

1. **每種出手方式在 Runtime 裡各有一套程式。** `internal/papercontrol/work.go` 為 E1、T1、B1、D1 各有一個 work kind（`MultiDayOpenKind`、`ChannelBreakoutOpenKind`、`BasisDeviationOpenKind`、`OpeningWeaknessOpenKind`），各自一個 Go 子指令（`month-end-signal`、`channel-breakout-ready`、`basis-deviation-ready`、`opening-weakness-ready`），`multiDayRule` 把策略 ID、設定檔路徑、事件名、原因字串寫死在 Go 裡。加一個策略等於加一條 Go 分支。
2. **名單和上限是手改的。** 日盤 4／多日 3／帳戶 7／28,000 這組數字寫在 `rules/tmf-multi-day-paper-1.7.0.yaml`、`tools/ops/lib/daily_release.py`、測試、`CLAUDE.md`，每加一個策略就要全部手改並出新 policy 版本。Owner 2026-11-01 已決定「上限隨策略數成長」，規則是固定的，數字卻還是人手算。
3. **訊號引擎塞在一個 29,301 行的 `backtest.py` 裡。** 新引擎要在 `command_signal` 加 `if engine_id in (...)`，在 `strategy.py` 的 `SUPPORTED_ENGINE_IDS` 加一行。沒有統一介面，也沒有「新引擎必須通過的」固定測試。
4. **錯誤寫在看不到的地方。** 08:15 訊號服務的 stderr 進 journald，Agent 的指令單讀不到；timeline 只留 `exit_code: 1`。11/6 換版演練失敗兩次、11/9 正式失敗一次，三次都只能寫 UNKNOWN。11/2～11/6 每天盤前一筆 `runtime` 告警，至今沒人知道是什麼。每個策略每天「有沒有算、算出什麼、為何不進」沒有紀錄，PR #258 的新准入門檻（每日判斷與回測比對）因此做不了。

## 目標與完成條件

- **加一個「出手方式 Runtime 已經會」的策略**：改動只有准入四檔＋名單一行，不碰 Go、不碰 policy 數字、不碰 `CLAUDE.md`；PR 只跑 CI，不需安全審查；從准入到換版半天內。
- **加一個新出手方式**：只新增一個引擎檔（Python）和它的測試，Runtime 用同一個 generic 流程跑它。
- **任何一步失敗**，`timeline <日期>` 都看得到是哪一步、哪個策略、哪一類原因；每個策略每天一筆判斷紀錄，Dashboard 能看。
- **換版前**，新版用最近交易日資料把 08:15 整條流程乾跑一遍，失敗就不准換，並印出失敗步驟。

## 做法

### A. 紀錄（先做，約一週，PR 走 Paper 路徑）

A1. **每策略每日判斷紀錄。** 08:15 評估完（含被 fallback 的日子）與 08:47 多日策略 ready 之後，每個 roster 策略寫一筆 `paper.strategy_judgment`：策略、版本、交易日、lane、原始訊號、有效訊號、進不進、不進原因（固定代碼，例如 `signal_not_triggered`、`regime_unknown`、`expiry_safety`、`lane_full`、`evaluation_unavailable`、`not_evaluated`）、資料截止日、訊號檔 SHA。存 SQLite，`timeline <日期>/judgments` 唯讀，Dashboard `/history/day` 帶出。這也是 PR #258 第 3 條門檻的資料來源。
A2. **每一步失敗都有 stage 與 cause。** #262 已把 `accept-selection` 做了；同樣方式推到 `capture-input`、`decide-signal` worker、各 host work、`prepare-daily`（`paper_candidate_seed_failed` 現在吞掉 stderr）、`rehearse`、`upgrade-paired`（#260）。只記固定 token，不記原文。
A3. **訊號服務的 stderr 進告警檔。** 失敗時把最後 20 行去敏後放進 `/var/lib/aiql-host/alerts/` 的 JSON，`status` 的 alerts 就看得到。去敏規則沿用 `operationlog` 的禁用鍵與 Dashboard allowlist。
A4. **告警分三類**：外部（券商逾時、資料源缺）、自家程式錯、資料不完整。`status` 與 Dashboard 用不同字顯示，Owner 一眼分得出是永豐的問題還是我們的。
A5. **查清 11/2～11/6 每天盤前那筆 `runtime` 告警**，用 A3 的輸出。

### B. 策略資料化（A 之後，分兩個 PR，各做安全審查）

B1. **名單一個檔、上限自動算。** 新增 `rules/paper-roster.yaml`：每個策略一行（ID、版本、lane、出手方式、引擎設定檔路徑）。`daily_release.py` 從它算 day／multi-day／account／planned-loss 上限（每策略 1 口＋4,000，天花板照 2026-11-01 Decision 的 6／3／9／36,000），產生 Context 與 policy 綁定；`rules/tmf-multi-day-paper-*.yaml` 的數字欄位改成「由 roster 推導」並由測試核對，不再手改。`CLAUDE.md`、`rules/README.md` 不再寫策略名單。
B2. **多日策略的 ready 流程 generic 化。** `work.go` 的四個 kind 合併成一個 `strategy-ready <strategy-id>`，Go 從 roster 讀該策略的引擎設定檔、持有天數、合約規則、事件名（事件名與原因字串改成 `strategy.<id>.*`），`multiDayRule` 寫死的表刪除。E1／T1／B1／D1 行為不變，由既有測試和回放證明。（2026-11-11 做完：E1／T1／B1 的三個 kind 與三個 Go 子指令合成 `open-multi-day` 一個迴圈，Runtime `multi-day-strategies` 列名單、`strategy-ready --strategy-id` 答 ready；roster 的 `generator` 欄位經 prepare-daily 寫進每個策略 Context 的 `entry`／`signal_config_reference`／`generator`；`multiDayRule` 表刪除，Host 與 Runtime 程式碼不再出現 E1／T1／B1 的 ID；control 事件 stage 為 `strategy.<id>.signal`，原因字串改成不帶策略名的 `strategy_ready_*`／`signal_runtime_*`。D1 的 `open-opening-weakness` 仍是 Go 綁定，留給下一輪。）
B3. **引擎獨立檔與固定介面。** `tools/backtest/lib/engines/<engine-id>.py` 一檔一引擎，統一介面（`view`／`decide`／`record`，已有雛形 `_Candidate`），`backtest.py` 的 `command_signal` 與 `strategy.py` 的 `SUPPORTED_ENGINE_IDS` 改成讀目錄登錄。新引擎要過一組固定測試：不偷看未來、訊號可重算、原因代碼在允許清單內。
B4. **換版前乾跑。** `prepare-daily` 多做一步：用新映像、最近完成交易日的輸入，跑 capture → propose → accept 全程（唯讀 SQLite 副本），任一步失敗就回 `rehearsal_failed` 加 stage，不產生候選。`upgrade-paired` 只接受乾跑過的候選。這把 11/6 那種「換上去才知道壞」擋在換版前。

### C. 順序與停工

- 做 A、B 期間**不加新策略**。現有七個照跑。
- A（約一週）→ B1（兩到三天）→ B2（兩到三天）→ B3、B4（各兩天）。每個 PR 獨立可換版，不綁在一起。
- 完成後第一個新策略用這條新路走一遍，計時，和本檔的完成條件對照。

## 不做的事

- 不把 Risk、Broker、Execution 的檢查放寬；資料化只影響「策略怎麼被宣告與排程」，不影響每筆單怎麼被擋。
- 不改每策略 1 口、帳戶只持淨部位的架構。
- 不在這輪做夜盤策略（issue #245）。

## 風險

- B2 把四條寫死路徑合一，等價性只能靠測試與回放證明；safety-reviewer 必審。
- A1 每天多寫七筆事件，timeline 一天約 2,400 筆已不好翻；`<日期>/judgments` 要是獨立視圖，不混進主 timeline 頁。
