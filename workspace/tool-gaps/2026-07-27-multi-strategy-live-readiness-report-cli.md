---
tool_gap_id: multi-strategy-live-readiness-report-cli-20260727
created_at: 2026-07-27T19:17:48+08:00
created_by: Validation Agent
status: open
task_id: experimental-paper-tmf-intraday
severity: medium
authority_effect: none
---

# Report CLI 多策略 Live Readiness 驗證缺口

## 缺少能力

`report live-readiness`目前只把Assessment的`strategy_id`與Context舊式相容欄位`strategy.id`比對，並只讀取單一`strategies/state/<strategy_id>/<version>.json`。它尚未依Context 1.4.0的`strategies`清單驗證第二個策略，也沒有可驗證`agreement_then_cash`組合Policy的Assessment契約。

## 本次影響

- Carry可依相容欄位完成確定性Live Readiness驗證。
- Price Shock Reversal與`tmf-carry-price-shock-agreement-then-cash`仍可建立待驗證Assessment，但不得宣稱已通過`report live-readiness`。
- 兩者結論最高維持`continue_paper`，不建立`live_eligible`建議，不啟用Live、不入金、不新增風險。

## 所需後續

另開平台開發任務，先擴充CLI契約，使Report Tool能辨識Context的`strategies`清單與組合Policy，再以新測試、Audit及Decision Impact Scan驗證。不得在本次投資盤後作業臨時修改程式。
