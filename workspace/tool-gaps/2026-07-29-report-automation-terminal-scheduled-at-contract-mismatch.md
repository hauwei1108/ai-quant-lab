---
gap_id: report-automation-terminal-scheduled-at-contract-mismatch-20260729
created_at: 2026-07-29T19:40:20+08:00
owner: Review Agent
status: open_non_blocking_current_terminal_completed
severity: low
---

# Report Automation Terminal參數契約不一致

## 發現

- `tools/report/CLI.md`的`report automation-run --phase terminal`範例沒有列出`--scheduled-at`。
- Report CLI解析器實際把`--scheduled-at`設為所有phase都必填；依文件直接執行Terminal時回傳`invalid_input`，且沒有建立Terminal Ledger。
- 唯讀核對解析器契約後，使用相同Start、Outcome與Run Artifact，只補上原主要預定時間`2026-07-29T18:45:00+08:00`重試一次，Terminal成功且Run雜湊相符。

## 影響

- 本輪增加一次受控重試；已納入最終AI Cost Observation。
- Paper帳戶、Risk、Broker、委託、部位及Live權限均不受影響；全帳戶仍為零曝險。
- 此缺口不允許重送交易、補造Ledger或放寬Automation時限。

## 所需修復

Governance Review另案統一CLI文件與解析器契約：若Terminal確實需要`--scheduled-at`，更新CLI.md與測試；若Terminal應從Start Ledger取得預定時間，則修改解析器並保留相容測試。修復須依Tool變更流程、Audit及Decision Impact固定點處理。

## 證據

- CLI契約：`tools/report/CLI.md`
- 成功Terminal：`workspace/automation/run-ledger/2026-07-29/day-post-market/20260729T184500+0800-terminal.json`
- 最終成本Observation：`workspace/cost/observations/2026-07-29/tmf-experimental-paper-postmarket-final.yaml`
