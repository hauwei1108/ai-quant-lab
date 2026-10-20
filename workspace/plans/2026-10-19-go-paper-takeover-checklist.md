# Go Paper 接管：啟用前檢查清單

依 `workspace/decisions/2026-10-19-go-paper-takeover.md` 決定 2（一次性例外），本清單在任何切換情境開始前 commit 固定，由 Owner 判定 `passed`／`failed`／`unknown`。建置者（本 session）只提供原始證據，不替 Owner 選結論。

## 路徑變更（2026-10-19 16:00，Owner 確認）

原計畫是 2026-10-20 05:30 用成對 Upgrade 接手執行中的 Paper。2026-10-19 14:51–14:54 Owner 為了換機型（t4g.small → t4g.medium，CloudFormation 外的變更）停機重開，舊主機因此進入 fail-closed：Recovery Gate 存在、全部 Paper timers 停用、Paper 容器停止，活動 Portfolio Context 也不在了。成對 Upgrade 必須以那份 Context 為起點，已不可行。15:42 以同版映像 `cb72d99b…` 做 recovery release，容器恢復健康，Gate 保留。

Owner 改選直接安裝：先以只更換 Host bundle 的 change set 安裝 Go Host（Paper 已暫停，Go 安裝只要求暫停且閒置），再由 Go 確認空手、清除 Gate、準備並切到新 Release、啟用 Paper。沒有 30 分鐘請求效期，change set 可在當晚執行。

## 綁定

- Source：`main` @ `07175ab0` 加上本分支的 heal-paper 修正（Runtime image 不受影響，只有 Host bundle 改變）
- Host bundle SHA-256：`5063cef4e56d41bbdd6bf3d350fec690bdd215c7390378d33d7b40e5ebb4ffea`（`source_revision` `a6a02349e569ae81a0fe4814376a3e7aa208d0b168c5856236eb9cc95d71d2e3`，S3 `infrastructure/host-control/5063cef4….tar.gz`，本機連續兩次建置位元相同）
- Runtime image（OCI index）：`681311246911.dkr.ecr.ap-east-2.amazonaws.com/ai-quant-lab-runtime@sha256:740f8fbd818be077beb8b1483db627c4a4ee07a326b0536697d8e0f143d9dfd4`（arm64 子映像 `sha256:8a851f615c03ac2d05746566d00d6447e52e496bd776ca686395322d9737fb75`）
- 目標 Release ID：`paper-go-takeover-20261020-07175ab0`（`starts_on` 為 2026-10-20；失敗後重來必須用新 ID）。10-19 22:01 走完 B5 後流程停下，這個 ID 沒有準備；10-20 由 Owner 批准走當日暫停修復，11:08 準備、11:12 以 `paused-repair-2026-10-20` 切版（`docs/operations/aws-cloud-runtime.md`「當日暫停修復」）。Runtime image 不變。
- Template：`07175ab0:deploy/aws/template.yaml`，SHA-256 `27dfd62143ca4e51d2201b3dd24f0d8a997ed4d07bf4ff820073cf8af878b510`，以 S3 `infrastructure/templates/27dfd621….yaml` 建立 change set
- 切換前狀態（2026-10-19 15:07–15:43 實測）：Host bundle `28463d2f…`；host-broker digest `cb72d99b…`；Paper 容器以 `cb72d99b…` 健康執行（recovery release）；全部 Paper timers 停用（`safe_paused=true`）；Recovery Gate 存在；活動 Portfolio Context 不存在；Live stopped；`paper_was_active=false`；daily-review timer enabled／active；EC2 為 t4g.medium（Stack 參數仍是 t4g.small，本次不處理）

## A. 安裝前（每項都要有原始證據）

1. `status`：Host bundle `28463d2f…`、Paper 容器健康、Live stopped，全部 Paper timers 都不是 active。
2. 新映像 ARM64 弱點掃描 Critical／High 為 0（cloud-runtime run 39207389110）。
3. change set `go-host-install-20261019` 的「變更」剛好 6 列，動作都是 Modify，不得有 Add／Remove；RuntimeInstance、ShioajiValidationAssociation、EBS 不得出現。
   - HostControlAssociation、AgentPaperHostAssociation（AWS::SSM::Association）：Replacement False。
   - CloudOperationsDocument、RuntimeReleaseDocument（AWS::SSM::Document）：Replacement 顯示 Conditional。兩者都設 `UpdateMethod: NewVersion`，實際是原名稱新增版本、不取代；預覽無法事先判斷才顯示 Conditional。
   - GitHubDeployRole、GitHubOperationsRole（AWS::IAM::Role）：Replacement False，原因是 Dynamic 的 ResourceReference（政策引用上面兩份文件的名稱）。文件不取代，政策內容就不變。
   - 參數：bundle `5063cef4…`、`PairedPaperUpgradeRequestKey` 與 `PairedPaperUpgradeRequestSHA256` 空白、mode `apply`，其餘 11 個沿用原值（`InstanceType` 仍是 t4g.small，不會觸及 RuntimeInstance）。
4. Owner 以「保留成功佈建的資源」執行。AWS 文件說明這個選項仍會把失敗的資源退回舊設定，也就是重跑舊安裝程式；Go 安裝失敗時會先自行還原，所以重跑舊版是冪等的。

## B. 安裝後、啟用前（Owner 判定）

B1–B2 的證據已於 2026-10-19 16:00 取得，B3 起依修正版 Host bundle 執行（`workspace/decisions/2026-10-19-go-paper-no-context-gate-recovery.md`）。

1. Stack `UPDATE_COMPLETE`；HostControlAssociation 結果 `host_control_installed`；AgentPaperHostAssociation 結果為 `paper_units_installed` 或 `paper_units_unchanged`。
2. Go `status` 的 Host bundle 為 `5063cef4…`，Paper timers 仍停用，Live stopped。
3. 修正版 Host bundle `5b8e9e8eba34233daef9a594c3c508a39f2bf37d7a778601ee1cd25023fca5c2`（`source_revision` `eabaea230b08e4d0ed8f7a61c9f0992470405106bcd81becadd1550b22e2823f`，本機連續兩次建置位元相同）安裝成功。Owner 執行的 change set 只改 `HostControlBundleSHA256`，預覽只有 HostControlAssociation 一列 Modify。`status` 顯示新 SHA。
   - 前一版 `91ca65cc…` 已於 19:27 安裝。19:30 的 `verify-no-context` 回 `broker_artifact_mismatch`：host Broker gateway 回報的是解析捷徑後的 `/srv/aiql/operational` 路徑，Go 不接受。`5b8e9e8e…` 修正了這一點（PR #105）。在此之前，Host control 的 `Recovery.snapshot` 都無法成功；容器內 Runtime 的快照有自己的別名處理，不受影響。
4. `verify-no-context`：Gate 為 0 bytes，時間約 2026-10-19 11:35；部位、活動委託與未知委託都是 0，`reconciled=true`，帳本 `pending_order=false`、`day_lane_flat=true`、`multi_day_held=false`。如果不是空手，就停在這裡另議平倉。
5. `agent-paper-recovery-cleanup-context` 成功（`stale_context_removed`），舊 Broker／Market Context 已移除。
6. Owner 看過 4 的原始結果，在對話中明確說「批准解鎖」後，才送出 `complete-no-context`。送出前在對話中貼出解碼後的完整 JSON，`gate` 逐字取自 4 的結果。預期結果：`recovery_completed_paused_no_context`，`gate_present=false`，timers 仍停用。

B4 到 B6 之間不要執行 deactivate、safe-close、portfolio-safety 等會 touch Gate 的動作，否則 Gate 身分會改變，解鎖會 fail closed。

寫程式 session 以外的檢查（Go Paper 首次接手）：2026-10-20 Owner 在對話中表示「這三個我早就看過了」，指 PR #96（Go 編排器）、#99（無 Context Gate 解鎖）與 #105（快照路徑別名）。

B3–B6 實測（時間為台北時間）：
- B3：10-19 21:51 `status` 顯示 `5b8e9e8e…`；10-20 10:01 再以 `expected_host_bundle_sha256` 確認（run 39356680206）。
- B4：10-19 22:00 `verify-no-context` 為 `verified_no_context_gate_retained`（run 39264971937）。隔夜後 10-20 10:03 重跑結果相同（run 39356825149）：Gate 身分 `5be498ca…` 未變，部位、委託、未知委託都是 0，`reconciled=true`，`stale_broker_context_present=false`。
- B5：10-19 22:01 `stale_context_removed`。
- B6：Owner 看過 10-20 10:03 的原始結果後，在對話中說「批准解鎖」。10:09 `complete-no-context` 結果為 `recovery_completed_paused_no_context`、`gate_removed=true`、`watchdog_started=true`、`timers_enabled_active=false`（run 39357317430）。
7. `paper-daily-prepare` 用新映像與 `source_release_id=paper-safety-20261016-26634aa5` 產生 `paper-go-takeover-20261020-07175ab0` 的 `prepared.json`（schema 2，image 等於上方 index digest）。

## C. 切到新 Release 後（Owner 判定）

B7 與 C1–C4 實測（2026-10-20，時間為台北時間）：
- B7：11:08 `portfolio_candidate_prepared`，`starts_on=2026-10-20`，image `740f8fbd…`，5 個策略，`paper_changed=false`（run 39362736676）。
- C1、C2：11:19 `paper-daily-migrate`（`object_key=paper-go-takeover-20261020-07175ab0/paused-repair-2026-10-20`）結果為 `portfolio_paper_configured`、`timers_enabled_active=true`，並記錄 `active_selector_rehearsal`（`decision_action=cash`，1 個候選因 FinMind HTTP 400 資料不可用）與 `regime_shadow_rehearsal`（Sideway／Normal，兩者都 match）（run 39363060948）。
- C3、C4：11:21 `status` 顯示 host-broker digest `740f8fbd…`；`aiql-portfolio-paper-tick.timer` enabled／active，tick 服務 11:21 結束且 exit 0；舊 premarket、intraday、session、eod timer 都是 not-found；Paper healthy；Live stopped；review timer disabled（run 39363876062）。
- C5：等待 Owner 判定後執行 `paper-review-enable`。


1. `paper-daily-migrate` 結果 `portfolio_paper_configured`，Release／image 等於綁定，`timers_enabled_active=true`。
2. 同 Runtime 演練證據存在：只帶 Release ID 的切版不論幾點都走 `active_selector_rehearsal` 與 `regime_shadow_rehearsal`。演練工具收到的設定檔路徑是 `/srv/aiql/paper/runtime/...`。
3. `aiql-portfolio-paper-tick.timer` 為 enabled／active；舊的 premarket、intraday、session、eod timer 都不是 enabled／active；Trial timers 未啟用。
4. Paper 與 Host Broker healthy，Live stopped，沒有 Recovery Gate。
5. 判定通過後才以 `paper-review-enable` 恢復 review timer。

判定不通過或無法判定：以 G0 deactivate／safe-close 讓 Paper 暫停且空手，修正 Go 後再恢復（決定 4，沒有退回舊 Bash 的路徑）。

## D. 之後的 operational_ready（不屬於本次啟用判定）

- 第一個正式 Go 日盤與夜盤觸發，service Result 與 exit code 有紀錄。
- 休市日 tick 以 `closed_session` 結束且沒有委託。
- 未走過的委託、成交、持倉、停損、歸零、對帳層標記 `not_observed`。
- 獨立告警路徑（Paper 暫停／Gate／tick 失敗）上線。
- Stack 參數 `InstanceType` 與實際 t4g.medium 對齊（之後的 Stack 更新若觸及 RuntimeInstance，會縮回 t4g.small）。
- 2026-11-16 前處理 artifact bucket 的整桶 30 天 lifecycle 規則：現行 bundle 物件到期後，任何重跑 HostControlAssociation（含換機）都會失敗。
