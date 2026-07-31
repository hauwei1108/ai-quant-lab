---
decision_id: tmf-paper-rc5-qa-gated-release-preparation-20260731
created_at: 2026-07-31T10:55:43+08:00
owner: AI Hedge Fund Manager
status: approved_in_progress
decision_type: operational_release_replacement
impact_scan_status: in_progress
unresolved_items: 8
---

# 準備取代RC4的QA-gated Operational Release

## 決定

依基金經理人指示「好的請繼續」，開始建立不能回填、具事前Operational QA Plan的新Release：

- 舊`tmf-paper-rc-20260730-4`維持不可變歷史且不得再計入Canary。
- 新Release暫定`tmf-paper-rc-20260731-5`，不改市場、商品、策略、資金、Risk、Broker、Paper範圍或Live權限。
- 建置期間暫停日盤盤前、夜盤盤前與夜盤進場三個新增風險入口；盤後、對帳、強制歸零及安全驗證保留。
- 新Automation Contract與Definition必須要求Runtime由`ops release verify`取得同一Release已綁定的
  `canary_entry` QA Decision，再交給Report CLI；不得寫死未來Decision ID或修改Frozen Definition。
- Release建置者與Operational QA Agent必須是不同Actor；本次建置者不得自行簽發QA通過。

## 安全邊界

- 不補跑2026-07-31已錯過的日盤盤前週期。
- 不呼叫Risk或Broker，不建立Paper、Simulation或正式委託。
- 正式Automation Runtime Smoke固定零交易權限。
- `failed`或`unknown`均維持新增風險入口暫停。
- 只有獨立QA的`canary_entry: passed`及全部CLI Gate通過後，才可恢復未來Canary入口。

