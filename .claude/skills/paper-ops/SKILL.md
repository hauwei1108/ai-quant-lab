---
name: paper-ops
description: Paper 營運：策略切換、部署或維護前後的計畫性暫停與同任務恢復、Paper 修復走快速通道或完整 Operational Release 的分流與獨立檢查、Runtime 週期驗證與完成狀態回報。要改變 Paper 狀態、修 Paper，或判斷 Paper 工作是否完成時使用。
effort: xhigh
---

# Paper 營運

本 skill 的任何步驟都不擋取消、停損、降低部位、歸零、Snapshot、Reconcile 與 Kill Switch：先降低風險並確認安全終態，再回到這裡。

## 開工

1. 一句話寫下目標、指定對象（Release、Context／Program、策略與版本）與可觀察的完成條件。
2. 依 [end-to-end-chain.md](references/end-to-end-chain.md) 畫出本次實際受影響的鏈與預期終態。
3. 用 `paper-status` 取得目前活動 Release、Context／Program、exact image、完整 timer set 與 Live 狀態。沒有活動 Task Context 時，Paper 工作 fail closed；不得從歷史 Context 推定權限。

## 分流：這次走哪一條

依預期的交易與安全行為判斷，不依改到哪個檔案或函式名稱判斷。

| 情況 | 走法 |
| --- | --- |
| 首次單日、固定單一策略日常 Experimental Paper，或 `rules/experimental-paper-fast-path.md` 定義的有界 Paper 策略名單 | `rules/experimental-paper-entry.md` 的五條安全線、受影響核心安全測試、一次同 Runtime 零委託演練。不加 Frozen QA Plan、獨立 Operational QA 或 Canary 天數 |
| 既有範圍內的有界修復（fast-path「既有範圍內的有界修復」全部條件成立） | 目標回歸、下表的獨立檢查、最終 exact image／Context 在 Paper 主機的同 Runtime 零交易演練（`rehearse`）。不宣稱 `operational_ready` |
| 不符合上兩列，且命中 [operational-release.md](references/operational-release.md)「何時適用」任一條件（觸發與排除條件只在該處維護） | 受影響範圍的完整 Operational Release 與獨立 QA，見同一份 reference；事前 QA 計畫目前沒有可用格式，該步驟一律 fail closed |

- 無法證明仍在原批准契約內，就不是有界修復，回到完整 Operational Release。標成「修 bug」不代表符合。
- 不得加重流程：已知但不突破五條安全線的問題、通知送達 `UNKNOWN`、非相關測試失敗、非本策略 Exposure 的平台能力，都不擋 Paper；記錄後繼續。
- 上述兩份 rules 檔綁定 SHA，只隨新 Paper Release 修改。本 skill 不重述其條文，衝突時以它們為準。

## 獨立檢查對照（Owner 2026-10-19 決定，修訂 2026-10-18 決定 7）

`rules/experimental-paper-fast-path.md` 所稱「未修改受測物的獨立人員／Agent」，以及安全路徑修改需要的獨立檢視，一律依下表（理由見 `workspace/decisions/2026-10-19-lighter-harness.md`）：

| 變更 | 算數的獨立檢查 |
| --- | --- |
| 既有範圍內的有界 Paper 修復，包含取消、歸零、對帳、冪等或安全證據 | `safety-reviewer` 子 Agent |
| Risk、Broker、Execution、Reconciliation 或 Paper 控制的修改（含部署、回滾、排程與恢復 Paper 的路徑） | `safety-reviewer` 子 Agent |
| 完整 Operational Release | `safety-reviewer` 子 Agent（Go Paper 首次接手除外，見下列） |
| 正式 Strategy Qualification（不含 Mandate 下由 Agent 自主建立的 Experimental Paper Qualification，見 `rules/strategy-lifecycle.md`） | `strategy-validator` 子 Agent 的證據檢查；涉及 Paper 控制程式時另加 `safety-reviewer` |
| Go Paper 首次接手 | 寫程式那個 session 以外的檢查：Owner 本人，或 Owner 另外啟動的獨立審查（例如 `/code-review ultra`） |
| 任何 Live 相關工作 | 同上；Live 最終批准由 Owner 親自執行 |
| 其他變更（文件、測試、一般程式與工具） | 目標測試，不另找審查 |

- 交給 `safety-reviewer` 的只有：diff 範圍、目標與完成條件、已跑測試的原始結果。不得替它選結論、降低門檻或要求忽略失敗情境。
- 同一 session 自己重看不算獨立；檢查者不得檢查自己寫的程式。
- 有 `CONFIRMED` 發現時不得回報完成：修正後重跑檢查，或交 Owner 決定。

## 計畫性暫停與同任務恢復

部署、切版、活動 Context 更換、計畫性維護或驗證需要暫停 Paper 時：

1. 暫停前記錄 `paper_was_active`，並精確確認當時活動 Release、Context、策略 Program、硬風險上限與該 Release 宣告的完整 Paper timer set 狀態。
2. `paper_was_active=true` 時，部署、修復、回滾、測試或局部驗證完成都不是終點。必須在同一任務內恢復原本已批准的 Paper，並驗證完整 timer set 都是 `enabled`／`active`、Paper healthy、活動 Context／Program 與 exact image 一致、Live stopped。未完成前不得宣稱任務完成。
3. 部署成功與部署回滾都適用。除非 Owner 明確要求保持暫停，不得把 Paper 留在 `disabled`／`inactive`，也不得把重新啟用交給下一個 session 或下一個交易日。
4. 不得盲目越過安全暫停：Broker、Risk、委託、部位、歸零或對帳任一安全終態不明時，Paper 保持暫停，先完成 Snapshot、Reconciliation、Recovery Gate 與必要的 Owner 批准；安全恢復後仍回到原任務完成恢復。

記錄與恢復已由 Go 編排器執行（`internal/papercontrol` 的 `migration.go`、`deployment_upgrade.go`、`deployment_release.go`、`deployment_recover.go`）：已知失敗時恢復暫停前的原 snapshot；Migrate 成功時啟用目標 Release 的完整 timer set，不看暫停前的 `paper_was_active`；成對 Upgrade 則在原本未啟用時保持暫停。終態不明時保留 pending 與 Recovery Gate，只能由正式恢復入口收尾，而且結果一律是 paused，`paper_was_active=true` 時仍須在同一任務內完成 resume。精確行為、`KeepPaused` 的限制，以及 Paper 原本在跑而 Owner 要求部署後保持暫停時的入口，以 `.claude/rules/paper-runtime.md`「計畫性暫停與恢復」為準。Agent 的責任是核對它的輸出是否達到上述終態，不另寫一套。

## 恢復時不補跑

- 恢復前先確認暫停期間錯過的關鍵時段；缺少週期紀錄時，恢復紀錄標為 `operational_not_ready`／cash，不假定該輪正常。
- 不補跑錯過的市場時段、不補單、不補造前置訊號或 Evidence。

## 策略切換

依 [strategy-switch.md](references/strategy-switch.md) 比對與執行。回報使用以下四階狀態，並核對指定策略與版本；舊策略健康、舊交易日或只改設定都不能代替新策略驗證：

1. 尚未切換
2. 新策略配置與必要接線已驗證，尚未實際啟動
3. 已實際啟動
4. 完整交易日已完成

`migrate-daily` 成功並以 `status` 核對後，更新 `workspace/releases/paper-current.yaml` 並 commit、push（欄位與來源見 `deploy` skill「發布流程」第 5 點）；它只是指標，不是權限，也不取代 `paper-status`。

## Paper 權限邊界

- Agent 可自主啟用、暫停、替換與淘汰 Experimental Paper 策略，以及跨 Session 持倉的條件，以 `rules/strategy-lifecycle.md` 為準；跨 Session 自主權不是通用豁免，缺少該策略版本的跨 Session 規則與證據時維持原歸零邊界。擴大商品、Session、硬上限、Paper／Live 權限屬 Owner 決定（`rules/decision-change-control.md`）。第 2 批驗收之前不加新策略、不改策略參數（`workspace/decisions/2026-11-12-paper-stage-agent-authority.md` 第六節第 4 條）。
- 會改變 Paper 狀態的主機動作（啟用、切換、安裝、遷移、恢復）：白名單內的由 Agent 經 SSM 指令單執行。Paper 階段的換版、解鎖並重開排程、換版失敗的收尾，符合 `workspace/decisions/2026-11-12-paper-stage-agent-authority.md` 第一節的條件、而且該項已經生效時 Agent 自己做、事後回報，否則先由 Owner 在對話中核准該次。`replay-entry`、計畫性的 `stop paper` 與單獨的 `install-control` 只在 Owner 於對話中點名該次之後做（同一決定第三節）。Owner 專屬的（`start` 等、直接帶請求的 `portfolio-recover`，以及還沒進指令單的 `recover-release`）由 Agent 寫出精確指令與預期結果、Owner 在主機執行。降低風險的 `aiql-agent-paper safe-close`／`deactivate` 不等任何確認或其他步驟；它們留下的鎖與暫停要 Owner 說可以才解，不拿來當換版或解鎖的捷徑。
- 正式 Runtime 發布照 `deploy` skill 的程序：由 Owner 的 `/deploy` 發起，或 Paper 階段符合上述決定第一節第 3 項條件時由 Agent 自己換版。主機動作、timer 與參數以 `docs/operations/paper-host.md` 為準。

## 完成回報

第一句是主目標的實際狀態。Paper／Live 與營運修復分開寫明 `code_fixed`、`control_plane_verified`、`runtime_started`、`full_cycle_completed`，四欄的值依 [end-to-end-chain.md](references/end-to-end-chain.md)「完成回報欄位」；未實際走過的委託、成交、持倉、停損、歸零、對帳層另外逐層標 `not_observed`。

## 參考

- [operational-release.md](references/operational-release.md)：完整 Operational Release 的觸發、證據分級、獨立 QA、Release 狀態、Runtime Cycle、Canary 與證據完整性。
- [end-to-end-chain.md](references/end-to-end-chain.md)：受影響鏈、Paper／Live 逐項判定、`not_observed`、完成欄位、執行鏈順序與告警路徑。
- [strategy-switch.md](references/strategy-switch.md)：策略切換的可行性比對、入口與驗證。
