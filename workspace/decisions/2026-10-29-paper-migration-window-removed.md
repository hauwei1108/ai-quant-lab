---
decision_schema_version: 1
decision_id: paper-migration-window-removed-20261029
date: 2026-10-29
owner: Repository Owner
status: approved_for_implementation
decision_source: On 2026-10-29 09:19 Taipei, while releasing paper-aws-20261029-6f494dd2, the Owner wrote "14:00 收盤後才能做 把這限制拿掉 不然很難開發" in the project thread.
authority_effect: no_change_to_paper_or_live_authority
investment_decision: false
risk_approval: false
execution_authorization: false
live_effect: none
---

# Paper 切換不再限制時窗

## Owner 決定（2026-10-29）

`aiql-agent-paper migrate-daily` 與 Host／Runtime 成對升級（`install-control … <request.json>`）不再限制在 08:15 前或 14:00 後執行，任何時間都可以。這取代 `workspace/decisions/2026-10-19-go-paper-takeover.md` 第 3 點「08:15 到 13:59 不切換」的程式限制。

## 不變的保護

- 切換時必須空手、沒有活動或未知委託、沒有 Gate 與 pending 操作；有部位時程式仍拒絕（`requireFlatBeforePause`／`verifyFlat`）。
- 切換前先停交易 timer 並暫停 Paper，失敗時成對恢復原 image／Context；終態不明時保留 Gate。
- 不改策略、商品、Session、口數或損失硬上限、Risk、Broker 唯一出口、Live 權限。
- `update-selector` 仍只在 08:15 前或 14:00 後執行（盤前決策讀 selector，盤中不改）；Trial 的 `switch-paper` 時窗與 `select-strategy` 的「08:15 前生效」也不在本決定範圍。

## 盤中切換的已知效果

當天已接受的盤前決策綁定舊 Release；切換後新 Runtime 不會依它進場（fail closed，等同 cash），隔天 daily review 會標 `day_source_release_mismatch`。這是可觀察的紀錄，不是故障。例外是 08:15 到 08:35 之間、舊 Release 還沒接受當天決策就切換：新 Release 會自己做盤前決策並可能在 08:47 進場，那是新 Release 完整檢查後的正常進場。當天有選到策略時，建議仍等收盤後再切。

## 回退

恢復 `internal/papercontrol/migration.go` 的時窗檢查並重建 Host 控制包。
