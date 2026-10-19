# Go Paper 接管：啟用前檢查清單

依 `workspace/decisions/2026-10-19-go-paper-takeover.md` 決定 2（一次性例外），本清單在任何切換情境開始前 commit 固定，由 Owner 判定 `passed`／`failed`／`unknown`。建置者（本 session）只提供原始證據，不替 Owner 選結論。

## 路徑變更（2026-10-19 16:00，Owner 確認）

原計畫是 2026-10-20 05:30 用成對 Upgrade 接手執行中的 Paper。2026-10-19 14:51–14:54 Owner 為了換機型（t4g.small → t4g.medium，CloudFormation 外的變更）停機重開，舊主機因此進入 fail-closed：Recovery Gate 存在、全部 Paper timers 停用、Paper 容器停止，活動 Portfolio Context 也不在了。成對 Upgrade 必須以那份 Context 為起點，已不可行。15:42 以同版映像 `cb72d99b…` 做 recovery release，容器恢復健康，Gate 保留。

Owner 改選直接安裝：先以只更換 Host bundle 的 change set 安裝 Go Host（Paper 已暫停，Go 安裝只要求暫停且閒置），再由 Go 確認空手、清除 Gate、準備並切到新 Release、啟用 Paper。沒有 30 分鐘請求效期，change set 可在當晚執行。

## 綁定

- Source：`main` @ `07175ab0` 加上本分支的 heal-paper 修正（Runtime image 不受影響，只有 Host bundle 改變）
- Host bundle SHA-256：`5063cef4e56d41bbdd6bf3d350fec690bdd215c7390378d33d7b40e5ebb4ffea`（`source_revision` `a6a02349e569ae81a0fe4814376a3e7aa208d0b168c5856236eb9cc95d71d2e3`，S3 `infrastructure/host-control/5063cef4….tar.gz`，本機連續兩次建置位元相同）
- Runtime image（OCI index）：`681311246911.dkr.ecr.ap-east-2.amazonaws.com/ai-quant-lab-runtime@sha256:740f8fbd818be077beb8b1483db627c4a4ee07a326b0536697d8e0f143d9dfd4`（arm64 子映像 `sha256:8a851f615c03ac2d05746566d00d6447e52e496bd776ca686395322d9737fb75`）
- 目標 Release ID：`paper-go-takeover-20261020-07175ab0`（2026-10-19 14:00 後準備，`starts_on` 為 2026-10-20；失敗後重來必須用新 ID）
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

1. Stack `UPDATE_COMPLETE`；HostControlAssociation 結果 `host_control_installed`；AgentPaperHostAssociation 結果為 `paper_units_installed` 或 `paper_units_unchanged`。
2. Go `status` 的 Host bundle 為 `5063cef4…`，Paper timers 仍停用，Live stopped。
3. Go `agent-paper-recovery-status`：模擬帳戶零部位、零活動委託、零未知委託，對帳一致；Gate 的成因與時間有證據，或明確標示 `unknown`。
4. 3 成立後，Owner 明確批准才執行 `runtime-complete-recovery` 清除 Gate。
5. `paper-daily-prepare` 用新映像產生 `paper-go-takeover-20261020-07175ab0` 的 `prepared.json`（schema 2，image 等於上方 index digest）。

## C. 切到新 Release 後（Owner 判定）

1. `paper-daily-migrate` 結果 `portfolio_paper_configured`，Release／image 等於綁定，`timers_enabled_active=true`。
2. 同 Runtime 演練證據存在（交易日 13:45 後執行為 `active_selector_rehearsal` 與 `regime_shadow_rehearsal`；清晨為 `offsession_selector_replay` 與 `night_input_rehearsal`）。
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
