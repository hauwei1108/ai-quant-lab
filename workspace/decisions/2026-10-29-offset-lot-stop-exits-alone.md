---
decision_schema_version: 1
decision_id: paper-offset-lot-stop-exits-alone-20261029
date: 2026-10-29
owner: Repository Owner
status: approved_for_implementation_disabled_until_release
decision_source: On 2026-10-29 the Owner chose "只讓停損的出場" on the project-thread card "互相抵銷的一組部位，其中一個停損時，另一個要不要一起出場？"; it takes effect with the next Paper Release.
authority_effect: paper_exit_behavior_only
investment_decision: false
risk_approval: false
execution_authorization: false
live_effect: none
---

# 抵銷部位：只讓停損的那個出場

## 情境

日盤每個策略各持 1 口；帳戶只持淨部位。一多一空互相抵銷的兩個策略，在帳戶上是 0 口（開盤時虛擬入場）。

## 決定

其中一個策略觸發自己的停損或持有期限時，只有它出場；另一個策略照自己的規則繼續持有，直到它自己的停損或 13:43 收盤。

- 出場的策略用自己的 1 口委託出場，帳戶因此實際持有另一個策略的部位。
- 這張委託讓帳戶多 1 口，所以 Risk 用新曝險的標準檢查：已驗證快照、帳戶口數上限、保證金、而且 Risk 狀態必須允許新風險。
- Risk 不允許時（例如當日虧損已封鎖新風險），停損的策略仍立即出場，但改為和夥伴一起虛擬出場，不下任何委託；夥伴的紀錄標為 `offset_partner_exit`。Risk 拒絕不可覆寫。
- 降低風險的範圍（program 過期、安全處理、Owner safe-close）以及 13:43 收盤，抵銷組一律一起虛擬出場，不增加帳戶口數。
- 只適用日盤 lot；多日 lot 仍只能在帳戶淨方向那一側用委託出場。

## 不變

每個策略 1 口、每張委託 1 口、日盤 4 口、帳戶 5 口、總計畫損失 16,000（`2026-10-29-independent-strategy-contract-cap.md`）；Paper only，Live 關閉。

## 回退

另立 Decision 改回「夥伴一起出場」，Release 一次。
