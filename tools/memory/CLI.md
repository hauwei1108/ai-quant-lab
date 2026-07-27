# Memory CLI

Memory CLI 只管理可驗證的組織記憶索引、召回紀錄與待驗證教訓。它不判斷 Market Regime、不選策略、不配置資金、不做風控、不改變策略生命週期，也不下單。

```text
memory health
memory index --as-of <含時區ISO-8601>
memory recall --index <memory-index.json> --as-of <含時區ISO-8601> --query <文字> [--agent <角色>] [--product <商品>] [--strategy <策略ID>] [--regime <狀態>] [--source-type <類型>] [--limit <1-50>] [--dry-run]
memory propose --file <memory-lesson.yaml> [--dry-run]
memory audit --index <memory-index.json>
```

## `index`

- 只索引 Repository 內既有的 Decision、Handoff、Observation、Run、Research、Validation、Risk、Portfolio、Broker、Execution、Market Regime、Signal、Live Readiness、Tool Gap 與非 Audit Report。
- 每個來源保存相對路徑、SHA-256、來源類型、知識時間及可驗證的結構化欄位。
- 不能確認知識時間的來源不進入索引，避免未來資訊洩漏。
- 知識時間晚於 `--as-of` 的來源不進入索引。
- 索引寫入 `workspace/memory/indexes/<日期>/`，相同內容冪等，不同內容不得覆寫。

## `recall`

- `--as-of` 不得晚於索引截止時間。
- 召回前重新驗證來源 SHA-256；來源改變時 fail closed。
- 查詢只回傳來源、時間、結構化中繼資料與匹配分數，不把未驗證文字轉成投資結論。
- 非 dry-run 將本次 Agent 看過的記憶來源保存於 `workspace/memory/recalls/<日期>/`。
- Recall Artifact 固定標記 `authority_effect: none`；它不是 Market、Portfolio、Validation、Risk 或 Execution 證據。

## `propose`

- 只接受 `status: proposed`、`created_by: Memory Agent` 的教訓候選。
- 必須分開列出 `facts`、`inferences`、`recommendations`，並為推論提供 0 到 1 的信心。
- 每個來源必須位於 Repository 內、不是 Memory 自己產生的檔案，且 SHA-256 完全相符。
- `authority_effect` 中 Policy、Strategy Lifecycle、Portfolio、Risk、Execution 與 Broker 必須全部為 `false`。
- 只寫入 `workspace/memory/lessons/proposed/`；沒有自動升級為正式規則或交易依據的命令。

## `audit`

- 驗證索引格式、截止時間、來源存在性與所有 SHA-256。
- 發現來源變動、遺失、未來知識或格式錯誤時，以非零 Exit Code 停止。

Exit Code：

| Code | 意義 |
|---|---|
| 0 | 成功 |
| 2 | 輸入無效 |
| 3 | YAML 能力不可用 |
| 4 | 來源、雜湊、時間或索引完整性失敗 |
| 5 | 權限或治理邊界不允許 |
| 6 | 未預期錯誤 |
| 7 | 不可變產物衝突 |
