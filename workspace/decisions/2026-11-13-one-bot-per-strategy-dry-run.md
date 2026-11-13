---
decision_schema_version: 1
decision_id: one-bot-per-strategy-dry-run-20261113
date: 2026-11-13
owner: Repository Owner
status: approved
decision_source: On 2026-11-13 14:52 Taipei the Owner wrote in the project chat "好像跟我想像的不一樣 我想要的是一個bot 一個策略 加快策略的dry run而已", and at 14:54 "但之後live是能無痛抽換策略的喔 還是正常的台指數量化交易程式怎麼做就學他們". At 14:56 the Owner chose "照方案做" on the decision card "要不要把台指期 dry run 改成一個策略一個 bot？" (plan document https://claude.ai/artifact/DCcUD7RDWaLpr3Tfs2Zw3W), whose stated consequence was "先做 D1 的 bot，再補其餘 6 個；舊 Paper 並行到新 bot 跑滿 5 個交易日；第一批第 3～5 步與 B3、B4 停。"
authority_effect: no_change_to_paper_or_live_authority
investment_decision: false
risk_approval: false
execution_authorization: false
live_effect: none
---

# 台指期 dry run 改成一個策略一個 bot、本機模擬成交

## Owner 決定（2026-11-13）

1. 策略的 dry run 改成「一個策略一個 bot」：每個 bot 只跑一個策略、自己一本帳、互不影響；加一個策略就是加一個設定檔、開一個 bot。
2. bot 的成交在本機用真實行情模擬（對自己不利的方向加滑價、扣手續費），不送單到永豐模擬環境。
3. bot 沒有自動鎖。行情讀不到就跳過那一分鐘並留紀錄；唯一的鎖是 Owner 手動停某個 bot（`STOP` 檔）。
4. 每個策略維持 1 口、計畫損失最多 4,000，寫在各 bot 的設定檔。
5. 順序：先做 D1 的 bot，再補其餘 6 個。現行 Paper（同一帳戶、永豐模擬環境）在新 bot 跑滿 5 個交易日之前照常運作、不再投入修改。
6. 進行中的優化第一批（`workspace/plans/2026-11-12-batch1-stop-self-locking.md`）第 3、4、5 步與策略引擎整理（B3、B4）停止。第 1 步已上線維持；第 2 步已合併，不特地為它換版；LINE 通知繼續，之後改接到 bot；D1 開盤 K 棒讀取失敗與 2027 休市表照舊要處理。
7. 之後轉 Live 的方向：策略檔不改，同一個 bot 把設定從模擬改成實單，實單統一經過下單閘門（現有的 Risk 與 Broker Tool）。換上或換下策略不需要改程式。

## 明確不包含

- 不開啟 Live、不授予任何實單或 Paper 權限。bot 的設定檔只接受 `mode: simulation`；下單閘門另提方案，由 Owner 核准後才做。第一次 Live、入金、放憑證仍只有 Owner 本人能做。
- 不關閉現行 Paper。關掉它要等新 bot 跑滿 5 個交易日後另外問 Owner（停 Paper 先問照舊）。
- 不刪除現行 Paper 的 Risk、Broker、Execution、對帳與緊急停止程式；它們留給 Live 的下單閘門使用。
- 不改 `rules/` 內綁定 SHA 的檔與現行 Paper 的 Release、Context、名單、Risk 上限。
- 不改 `workspace/decisions/2026-10-31-paper-to-live-admission.md` 的准入條件。本機模擬下「對帳不符與錯單」那一條沒有外部對照，要改成 Live 前的「下單路徑驗收」；這個修訂在第一個策略接近准入前另外提給 Owner 決定。
- 把 bot 裝上主機（新的常駐服務）是部署，照 `workspace/decisions/2026-11-12-paper-stage-agent-authority.md` 與主機指令單的現行範圍辦；範圍外的步驟先問 Owner。

## 已知代價（方案文件已向 Owner 說明）

- dry run 期間不再驗證帳戶層的淨部位、聯合上限與和永豐的對帳；這些在接上實單前以「下單路徑驗收」補驗。
- 模擬成交可能比實際樂觀；實盤滑價只有 Live 才知道。
- 沒有第二本帳可以對；帳本錯誤靠每日判斷與回測重跑比對發現。
- 各 bot 的損益相加不等於一個期貨帳戶的損益（真帳戶多空互抵、保證金不同）。
- 每個策略自己的出手頻率不會變多。

## 影響檢查

1. 權限、資金與 Live 邊界：無變更；bot 沒有送單路徑。
2. Risk、Broker、Execution、Reconciliation：現行程式不動；bot 不呼叫它們。
3. Context、Policy、Strategy、CLI Contract：新增 `bot` CLI（`tools/bot/CLI.md`、`tools/REGISTRY.yaml`）與 `strategies/bots/` 設定檔；策略版本與凍結的 Signal 設定不變，訊號仍由 `backtest signal` 計算。
4. 部署、Automation、回滾：bot 上主機另一個 PR；回滾是停掉 bot 的服務，現行 Paper 不受影響。
5. Secret、通知與資料安全：bot 不讀金鑰，行情經既有 Host Broker gateway 的唯讀命令。

## Rollback

Owner 說一句即可停止：停掉 bot、把本檔 `status` 改為 `superseded`，現行 Paper 與第一批優化的分支都還在。
