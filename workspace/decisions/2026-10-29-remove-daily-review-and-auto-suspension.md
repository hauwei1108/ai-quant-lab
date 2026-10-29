---
decision_schema_version: 1
decision_id: paper-remove-daily-review-and-auto-suspension-20261029
date: 2026-10-29
owner: Repository Owner
status: approved_for_implementation_disabled_until_release
decision_source: On 2026-10-29 the Owner chose "整個拿掉(建議)" on the project-thread card "07:45 的每日檢討要怎麼處理？" (21:04 Taipei) and approved the plan workspace/plans/2026-10-29-remove-leftover-paper-steps.md by merging PR #185; it takes effect with the next Paper Release.
supersedes:
  - portfolio-daily-research-review-20260929
  - the per-strategy auto-suspension of workspace/plans/2026-10-28-paper-portfolio-program.md (PR #163, #165)
  - items 1 (review-enable, resume-strategy) and 4 of agent-host-deploy-20261029
authority_effect: removes_non_trading_review_only
investment_decision: false
risk_approval: false
execution_authorization: false
live_effect: none
---

# 拿掉 07:45 每日檢討、影子帳本與自動停用

## Owner 決定（2026-10-29）

Owner 說：「7:45檢討 好像也不必要 我們自己在跑一段時間後來檢討」，並在卡片上選「整個拿掉(建議)」。

1. 平日 07:45 的 `aiql-daily-review` 排程、每日研究覆盤紀錄、每個策略的影子帳本（回測成交程式算的虛擬損益）與依 `rules/strategy-suspension-tmf-day-1.0.0.yaml` 的自動停用一起拿掉。策略不再因影子或實際帳本自動停用；其他不進場的原因（資料不足、訊號未觸發、Risk 拒絕）不變。
2. 每個策略的成績只看 Paper 帳本裡每一筆已平倉的 1 口（策略、版本、進出價、成本、淨損益、平倉原因），Dashboard 策略頁與交易頁從帳本每次修訂的歷史讀出，不限最近 128 筆。何時檢討、要不要換策略，由 Owner 跑一段時間後自己決定。
3. 主機指令單移除 `review-enable` 與 `resume-strategy`。Owner 更新 `ai-quant-lab-paper-host` stack 之前，這兩個動作仍能送到主機，但新版會回 `control_arguments_invalid`。
4. 新版控制包安裝時停用並移除 `aiql-daily-review.{service,timer}`。部署、切換、升級、修復與恢復流程不再暫停或恢復這個排程。
5. 主機 SQLite 裡既有的覆盤、影子與停用紀錄不刪、不遷移；新版只是不再讀寫。

## 不變

進場、停損、平倉、對帳、Risk 上限、Broker 路徑、夜盤與帳本格式都不變。每個策略 1 口、計畫虧損 4,000 元；帳戶日盤最多 4 口、每日總損失 16,000 元。

## 已知風險

- 沒有自動停用後，一個持續虧損的策略會一直按規則進場，直到 Owner 檢討後換版或移出名單。每日總損失上限 16,000 元仍由 Risk 強制。
- 回滾到前一版控制包會裝回 review 單元檔，但不會重新啟用排程。
