# Go Paper 接管：啟用前檢查清單

依 `workspace/decisions/2026-10-19-go-paper-takeover.md` 決定 2（一次性例外），本清單在任何切換情境（含 `paper-daily-prepare`）開始前 commit 固定，由 Owner 判定 `passed`／`failed`／`unknown`。建置者（本 session）只提供原始證據，不替 Owner 選結論。

## 綁定

- Source：`main` @ `07175ab0` 加上本分支的 heal-paper 修正（Runtime image 不受影響，只有 Host bundle 改變）
- Host bundle SHA-256：`5063cef4e56d41bbdd6bf3d350fec690bdd215c7390378d33d7b40e5ebb4ffea`（`source_revision` `a6a02349e569ae81a0fe4814376a3e7aa208d0b168c5856236eb9cc95d71d2e3`，S3 `infrastructure/host-control/5063cef4….tar.gz`，本機連續兩次建置位元相同）
- Runtime image（OCI index，與現行 `cb72d99b…` 同格式）：`681311246911.dkr.ecr.ap-east-2.amazonaws.com/ai-quant-lab-runtime@sha256:740f8fbd818be077beb8b1483db627c4a4ee07a326b0536697d8e0f143d9dfd4`（arm64 子映像 `sha256:8a851f615c03ac2d05746566d00d6447e52e496bd776ca686395322d9737fb75`）
- 目標 Release ID：`paper-go-takeover-20261020-07175ab0`（2026-10-19 14:00 後準備，`starts_on` 為 2026-10-20；切換後才失敗或改期時，必須重新準備並使用新 ID，不得重用）
- Template：`07175ab0:deploy/aws/template.yaml`，SHA-256 `27dfd62143ca4e51d2201b3dd24f0d8a997ed4d07bf4ff820073cf8af878b510`，固定以 S3 `infrastructure/templates/27dfd621….yaml` 建立 change set
- 切換前活動 binding（2026-10-16 Owner 紀錄）：Release `paper-safety-20261016-26634aa5`、image `681311246911.dkr.ecr.ap-east-2.amazonaws.com/ai-quant-lab-runtime@sha256:cb72d99b3fa1f11e85c57f155b033761b30088fe21e1dca7c096ac6658ac466c`、Context `bb27e0f890befc532e2399185d1739709ad6d94633e718f3a06f2ecd6efb6115`、Program `35576c5f3db2aa5f965c4f2f178d0615fdc2204b71edf5eb80f8cc31571bf96f`。image 完整路徑由 ECR repository 與 host-broker digest 推得；Context、Gate、pending 與部位最後由 Go 在暫停前檢查，不符時在任何變更前拒絕
- 切換時段：2026-10-20（二）05:30–06:30 台北時間。夜盤 05:00 收盤後、日盤前，舊 tick 閒置、夜盤空手；`night_input_date` 為 2026-10-19，走不呼叫模型的 off-session 演練。最晚 06:30 按下執行，讓含失敗退回的最長流程在 08:15 前結束

## A. 切換前（每項都要有原始證據）

1. `status`：Host bundle 仍為舊版 `28463d2f…`、host-broker digest `cb72d99b…`、Paper healthy、Live stopped、root 可用空間大於 1.5 GB。
2. `agent-paper-status`：Release／Program 等於上方 binding、`day_lane_flat=true`、`multi_day_held=false`、沒有 pending 委託。
3. 記錄 `paper_was_active` 與完整 timer set：session、premarket、intraday、eod、tick 五個固定 timer，加上 Trial timers 與 review timer。預期只有 premarket、intraday、tick 為 enabled／active，Trial timers 全部未啟用。
4. 台北時間在 05:00–06:30 之間。
5. 新映像 ARM64 弱點掃描 Critical／High 為 0（cloud-runtime run 39207389110）。
6. 舊主機 `paper-daily-prepare` 用新映像成功產生 `/srv/aiql/daily-candidates/paper-go-takeover-20261020-07175ab0/prepared.json`（schema 2，image 等於上方 index digest）。
7. 切換請求由 `scripts/paper-upgrade-request.py` 在 Owner 已開好 Console 時才產生，效期 30 分鐘，`night_input_date=2026-10-19`；以 `--checksum-sha256` 上傳到 `paper-controls/`。
8. apply change set 的「變更」剛好 4 列，動作都是 Modify、Replacement 都是 False：HostControlAssociation 與 AgentPaperHostAssociation（AWS::SSM::Association）、CloudOperationsDocument 與 RuntimeReleaseDocument（AWS::SSM::Document）。不得有 Add／Remove；RuntimeInstance、ShioajiValidationAssociation、IAM、EBS 不得出現。參數：bundle `5063cef4…`、請求 key／SHA 等於 A7、mode `apply`，其餘 11 個沿用原值。
9. 防止半新半舊的保護：AWS 文件說明「保留成功佈建的資源」仍會把失敗的資源退回舊設定，也就是重跑舊 bundle 的安裝程式，而舊安裝程式不檢查 Go 的復原狀態。按執行前，S3 上舊 bundle `28463d2f…` 的目前版本暫時換成無效內容，使這種重跑在 SHA 檢查就停止；原內容保留為舊版本，切換定案後立即還原並核對 SHA。

## B. 切換後、啟用前（Owner 判定）

1. Stack `UPDATE_COMPLETE`，主機執行的 bundle SHA 與 image digest 等於上面綁定。
2. Upgrade 結果為 `paper_upgrade_applied`，回傳的 Release／image 等於請求 target；Context／Program 為 Upgrade 從候選推導並回傳的值，且與活動 binding 一致。
3. off-session 演練證據存在：`offsession_selector_replay` 與 `night_input_rehearsal`（清晨切換、`night_input_date` 為前一交易日時走這條路徑；若在交易日 13:45 後切換則改為 `active_selector_rehearsal` 與 `regime_shadow_rehearsal`）。
4. `paper_was_active=true` 時，`aiql-portfolio-paper-tick.timer` 為 enabled／active；舊的 premarket、intraday、session、eod timer 都不是 enabled／active；Trial timers 未啟用。
5. Paper 與 Host Broker healthy，Live stopped，沒有 Recovery Gate。Paper 容器啟動時間與 host-broker PID 晚於 Upgrade 結束時間時，記錄 watchdog 是否介入（本版 heal-paper 已在取得鎖後重新檢查健康，預期不會重啟）。
6. 判定通過後才以 `paper-review-enable` 恢復 review timer（成功的 Upgrade 不會自動恢復）。
7. 判定通過後，cleanup change set 清空 paired 參數（只修改 HostControlAssociation），S3 舊 bundle 已還原且 SHA 等於 `28463d2f…`。

判定不通過或無法判定：以 G0 deactivate／safe-close 讓 Paper 暫停且空手，修正 Go 後再恢復（決定 4，沒有退回舊 Bash 的路徑）。Upgrade 在暫停前拒絕時主機不變，以新請求與新 change set 重試；暫停後的已知失敗由 Go 自動退回原版本，之後需要新的準備與新 Release ID；未知結果走 recover change set，結束後以 `paper-portfolio-recover` 的 verify 與 resume 在同一任務內恢復。

## C. 之後的 operational_ready（不屬於本次啟用判定）

- 休市日 tick 以 `closed_session` 結束且沒有委託。
- 第一個正式 Go 日盤與夜盤觸發，service Result 與 exit code 有紀錄。
- 未走過的委託、成交、持倉、停損、歸零、對帳層標記 `not_observed`。
- 獨立告警路徑（Paper 暫停／Gate／tick 失敗）上線。
- 2026-11-16 前處理 artifact bucket 的整桶 30 天 lifecycle 規則：現行 bundle 物件到期後，任何重跑 HostControlAssociation（含換機）都會失敗。
