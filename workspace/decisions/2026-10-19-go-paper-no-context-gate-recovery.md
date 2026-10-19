# Go 主機上無 Context 的舊式 Recovery Gate 一次性解除

Owner 於 2026-10-19 在 Claude Code session 以 plan mode 核准方案「在 Go 主機上安全解鎖並啟動 Paper」。範圍不變：不改策略、商品、Session、持倉／損失硬上限、Risk、Broker 唯一出口或 Live 權限。

## 已證實的事實

- 2026-10-19 11:35 台北時間，舊 Bash 主機例行 `poll-risk` 查券商連續兩次 `ShioajiTimeoutError`。failure-safety 的 close-day 與 reconcile 也失敗，於是建立空的 Recovery Gate，並停用全部 Portfolio timers。之後沒有任何 Portfolio 程序在管風險。
- 15:42 同版映像 `cb72d99b…` 的 recovery release 依舊主機程式刪除了活動 Context。
- 15:58 起主機改由 Go Host bundle 控制。
- Go 的 `CompleteRecovery` 與所有 `paper-portfolio-recover` 模式都需要活動 Context，所以無法查核或解除這個 Gate。
- Go 切版把正規化後的 `/srv/aiql/operational/runtime/...` 傳給 `aiql-paper-tools`，但 `aiql-paper-tools` 只接受 `/srv/aiql/paper/...`，所以切版一定會在演練失敗。

## Owner 決定

1. **新增兩個 `paper-portfolio-recover` 模式，只用於這一次舊式 Gate。**
   - `verify-no-context`：查核用。在沒有活動 Context 時，以兩次 Simulation 快照加上最後一份 Program（`paper-safety-20261016-26634aa5`，`program_sha256` `35576c5f3db2aa5f965c4f2f178d0615fdc2204b71edf5eb80f8cc31571bf96f`）的 canonical reconcile，回報部位、活動委託、未知委託、帳本狀態與 Gate 身分。
     - reconcile 只在帳本追加對帳紀錄，不送出也不取消委託。
     - 舊 Broker／Market Context 還在時照樣查核並回報 `stale_broker_context_present`，不讓殘留檔遮住帳戶狀態。
     - 永遠不解除 Gate。
   - `complete-no-context`：重做全部查核，並綁定 verify 回報的 Gate 身分（`mtime_ns`、`size`、`sha256`、`identity`），全部成立才移除 Gate。
   - 只接受大小為 0、建立時間在 2026-10-19 00:00 到 15:58（第一次 Go Host 安裝）之間的舊式 Gate。
   - Context 與任何進行中標記都必須不存在。進行中標記包含 Go 與舊 Bash 主機的 `*.pending*`：在 state、runtime、mirror 與 automation 目錄的頂層掃描；舊 Bash 只靠 trap 清除這些檔，所以中斷後會殘留。解除前舊 Broker／Market Context 也必須已由 `agent-paper-recovery-cleanup-context` 移除。
   - 必須 timers 全停、服務閒置、Live 停止、映像與 Host Broker 隔離一致、快照 90 秒內。
   - 不啟用 timer，不寫回 Context，不送出或取消委託，不碰 Live。移除 Gate 後與既有 `runtime-complete-recovery` 一樣啟動 `aiql-watchdog.timer`；watchdog 只監看並以同一 exact image 重建 Paper 容器，不啟動交易。
2. **批准綁定。** `complete-no-context` 只能在 Owner 於對話中看過 `verify-no-context` 的原始結果、並明確說「批准解鎖」之後送出。guard 的確認提示只顯示 base64url，看不出 mode，所以送出前必須在對話中貼出解碼後的完整 JSON；送出時以同一字面字串經 guard 確認。
3. **這是本規則的明示例外。** `CLAUDE.md`「沒有活動 Task Context 時 Paper 工作 fail closed」在此有一個例外：只限上述兩個模式，只有查核與解除這一個舊式 Gate 的效果，不授予任何交易權限。使用後開 issue，在下一個 Host bundle 刪除這兩個模式。
4. **切版路徑修正。** `activateDaily` 傳給 `aiql-paper-tools` 的設定檔路徑改用 `/srv/aiql/paper/runtime/...`，並確認它與實際寫入的是同一個檔案。
5. **錯誤原因不再被收合。** `verifyFlat`／`requireFlatBeforePause` 失敗時，在 details 帶出快照的原始錯誤碼或數量，錯誤碼本身不變。公開輸出只放行 snake_case 錯誤碼與 0–10000 的整數計數。
6. **Console 例外。** `workspace/decisions/2026-10-19-go-paper-takeover.md` 決定 1 的一次性 Console 例外，涵蓋這個修正用的 Host bundle change set（只改 `HostControlBundleSHA256`）。
   - 第一個修正 bundle `91ca65cc…` 於 19:27 安裝。19:30 的 `verify-no-context` 帶出 `broker_artifact_mismatch`：Host control 的 `Recovery.snapshot` 不接受 host Broker gateway 解析捷徑後回報的 `/srv/aiql/operational` 路徑。
   - Owner 在對話中同意再走一輪：修正 PR #105、bundle `5b8e9e8e…`，以同樣只改 `HostControlBundleSHA256` 的 change set 由 Owner 執行。範圍不變。

## 不包含

- 手動重建 Context、手動刪除 Gate、修改映像或 SSM 範本。
- 有部位或委託時的平倉方式：若 `verify-no-context` 發現有部位或委託，就不解除 Gate、不切版，平倉方式另提方案。
- Dashboard、`InstanceType` 參數漂移、S3 lifecycle 規則：另開 issue。

## 驗證與完成

- 驗證：目標測試、`safety-reviewer`，以及 Owner 的寫程式 session 以外審查（Go Paper 首次接手）。
- 正式環境依序：
  1. `status`
  2. `verify-no-context`（舊 Broker Context 還在時也能查核）
  3. `agent-paper-recovery-cleanup-context`
  4. Owner 批准
  5. `complete-no-context`
  6. `paper-daily-prepare`
  7. `paper-daily-migrate`
  8. Owner 依檢查清單判定
- 在 `complete-no-context` 之前不要執行 deactivate、safe-close、portfolio-safety 等會 touch Gate 的動作，否則 Gate 身分改變，這個模式就會 fail closed。
- 完成回報分開寫 `code_fixed`、`control_plane_verified`、`runtime_started`、`full_cycle_completed`。
