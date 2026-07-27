---
gap_id: risk-snapshot-timestamp-yaml-contract-20260724
created_at: 2026-07-24T15:50:04+08:00
reported_by: Risk Validation Workflow
workflow: risk-real-broker-zero-margin-validation
step: broker-snapshot-freshness
status: resolved
---

# Risk Snapshot 時間欄位的 YAML 契約不一致

## 現象

`tools/risk/CLI.md` 的 Broker Snapshot 範例將 `as_of` 寫成未加引號的 ISO 時間。PyYAML 會把這個值解析為 datetime 物件，但 Risk Tool 的 `parse_timestamp` 目前只接受字串，導致有效快照被誤判為無時間戳。

## 證據

- 第一次 Decision：`risk-efa4f8989837bb6fa38b`
- `broker_snapshot_current`：failed
- `actual`：null
- 同一時間值加上引號後，第二次 Decision `risk-91f11e828e314ceb78fb` 正確計算快照年齡約 2.78 分鐘並通過。

## 暫時契約

所有 Risk Snapshot 的 `as_of` 必須明確寫成 YAML 字串：

```yaml
as_of: "2026-07-24T15:47:13+08:00"
```

## 建議平台修正

另行進入平台開發模式後：

1. 讓 Risk Tool 同時接受 timezone-aware datetime 與 ISO 字串。
2. 修正 CLI 文件範例，明確加上引號。
3. 增加未加引號 YAML timestamp 的回歸測試。

本問題未改變 Risk 拒絕結果，且使用明確字串後已完成本次驗證。

## Broker Snapshot CLI 緩解

2026-07-24 新增的 `broker snapshot` 固定輸出 JSON，`as_of` 天然為字串。真實 Snapshot 已由 Risk Tool 正確計算年齡並通過 freshness 檢查。

底層 Risk CLI 對未加引號 YAML timestamp 的相容性問題仍待平台修正，因此本 Gap 維持非阻塞開啟。

## 2026-07-24 平台修正

- `parse_timestamp` 已同時接受 ISO 字串及 PyYAML 解析出的 timezone-aware `datetime`。
- 無時區 datetime 仍採 fail-closed 拒絕。
- CLI 範例已將 `as_of` 明確加上引號。
- 已增加 aware datetime、ISO 字串與 naive datetime 的回歸測試。

本 Gap 已解除。
