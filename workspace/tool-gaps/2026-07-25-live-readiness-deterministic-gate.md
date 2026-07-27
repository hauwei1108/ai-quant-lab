---
tool_gap_id: live-readiness-deterministic-gate-20260725
created_at: 2026-07-25T10:40:00+08:00
owner: Validation Agent
status: resolved
severity: resolved
workflow: workflows/live/readiness.md
---

# 缺少可強制驗證的 Live Evidence Sufficiency CLI

## 缺口

目前已有六個證據領域、模板與 Agent 判定流程，但沒有 CLI 強制驗證 Assessment 引用的 Market、Signal、Portfolio、Risk、Broker、對帳、通知、保證金與費率證據，也沒有受治理的 `experimental_paper → live_eligible` 建議狀態轉換。

## 所需 CLI 契約

```text
report live-readiness --assessment <assessment.yaml> --context <versioned-paper-context.yaml>
strategy recommend-live --id <strategy> --version <version> --assessment <verified-assessment.json>
```

規則：

- 驗證全部證據 SHA-256、活動 Context、Protocol 與 Strategy State。
- 任一完整性、對帳、Paper／正式隔離、非零日終部位、未處理重大異常或通知演練失敗都拒絕。
- 六個領域分別輸出 sufficient／insufficient／uncertain 及缺口；不得只用盈虧或固定交易筆數通過。
- `recommend-live` 只建立不可變建議，不啟用 Live、不入金、不解除 Kill Switch。

## 完成結果

- `report live-readiness`已驗證活動Paper Context、Protocol、策略狀態、六領域結論與所有證據SHA-256。
- 舊式未綁定雜湊的Evidence最高只能得到`continue_paper`。
- 通過的策略狀態會先保存不可變Snapshot，避免後續生命週期變更破壞既有稽核鏈。
- `strategy recommend-live`只接受受治理verified目錄內、決策為`recommend_first_live`且全部Evidence綁定雜湊的結果。
- 轉為`live_eligible`仍不開啟Live、不入金、不解除Kill Switch，也不產生券商委託。
- Report CLI 16項測試、Strategy CLI 18項測試均通過；真實初始Assessment已確定性驗證為`continue_paper`，並成功拒絕`recommend-live`。
