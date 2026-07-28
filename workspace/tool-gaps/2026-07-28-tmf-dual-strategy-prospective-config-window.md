---
gap_id: tmf-dual-strategy-prospective-config-window-20260728
created_at: 2026-07-28T08:22:45+08:00
reported_by: Strategy Runtime Agent
workflow: workflows/daily/pre-market.md
step: 對Context 1.4.0兩個Experimental Paper策略各執行一次Paper Signal
status: open
severity: blocking_new_risk
---

# TMF雙策略凍結Config無法評估首個前瞻交易日

## 需要的 CLI 契約

`strategy evaluate`必須能在不修改已凍結策略、Config或歷史證據的前提下，以Context指定的策略版本、最新完整日盤、同日Market Regime與`as_of`產生前瞻Paper Signal；或由版本化治理明確提供可延伸至前瞻日期的新Config引用。

## 為何阻塞

- Carry的Context Config `workspace/research/cycles/research-20260725-prior-day-carry-intraday/tmf-prior-day-carry-intraday-exploratory.yaml`固定`end_date: 2026-07-24`。
- Price Shock的Context Config `workspace/validation/configs-price-shock-intraday/tmf-price-shock-baseline.yaml`固定`end_date: 2026-07-24`。
- 兩個策略在2026-07-28盤前均以`--as-of 2026-07-27 --purpose paper`各執行一次；Strategy CLI分別回傳`signal_date_outside_config`，run_id為`36389a1340c744e9af752a6f59f191c9`與`04cbbd653ec44c43ada6ba7e7b7f0ac5`。
- 因兩個Signal都未建立，Context要求的`portfolio align --purpose paper_planning`、Portfolio決定、Risk Proposal與Execution Authorization均不得建立。

## 不可採用的繞過方式

- 不得臨時修改Config的`end_date`、複製未經Context雜湊綁定的新Config或改Strategy Runtime。
- 不得重跑同一策略、手工推導Signal、沿用2026-07-24 Signal或依已實現損益選擇策略。
- 不得跳過Alignment、用MKT追價、建立未通過Risk Tool的委託或登入正式帳務。

## 建議建立順序

1. 由Governance Review確認前瞻Paper Signal應採「資料截止日與研究Config期間分離」或「每日版本化前瞻Config」契約。
2. 若需改Context、Config或Tool，建立新版本、重算全部受影響SHA-256並完成決策影響固定點。
3. 通過Strategy、Portfolio、Report Audit與Automation契約測試後，下一個完整交易日再執行；不得補做或改寫本次失敗決定。
