# Artifact 生命週期與棄用治理決策

- `decision_id`: `artifact-lifecycle-inventory-and-deprecation-governance-20260731`
- `decided_at`: `2026-07-31T20:24:57.3911567+08:00`
- `decided_by`: `AI Hedge Fund Manager`
- `status`: `approved_pending_propagation`
- `impact_scan_status`: `blocked`
- `risk_or_authority_change`: `false`

## 決定

工作樹與版本化 Artifact 固定使用 `Active／Superseded／Retained／Excluded／Quarantined` 五種生命週期。
每個工作樹項目必須透過互斥且有預設拒絕的規則，取得來源、用途、保留方式與可提交性判定。

- `Active`：只接受明確 allowlist；仍不代表可提交或可放行。
- `Superseded`：保留歷史與取代鏈，不以刪除偽造乾淨狀態。
- `Retained`：保存不可變 Evidence、Decision、Checkpoint、Release 與治理歷史。
- `Excluded`：不屬本次變更或為生成型 Runtime；原地保留，不 stage、commit、reset 或批次刪除。
- `Quarantined`：只引用安全索引，不開啟、不列出路徑、不複製、不刪除、不改寫、不提交。

## 本次處置

本次只完成分類與版本化邊界，沒有刪除、移動、reset 或修改任何 Frozen／隔離原文。
舊版 Policy、Change Set、RC8 Contract、RC10 Draft Manifest 與舊 QA Handoff 依其角色保留歷史，
並以新版 Policy／Change Set或後續 Release／Handoff 建立 superseding 關係。

路徑級快照已更新並分類 `531` 個變更項目：`Active 44`、`Retained 278`、`Excluded 208`、
`Quarantined safe-index-only 1`、`Unclassified 0`。快照 SHA-256 為
`d8acfb6d88140a251be7b8d04eddcd6c67e875d4487999e2b87f1bb081db56b3`。新增六項都是已授權的
RC11 Contract、PAUSED Definition、Release／Audit Scope 與影響掃描路徑；隔離類未列路徑、未讀原文。

版本化邊界固定為：

- Inventory `1.0.0`：`699aafd361e9048086c0949cb4dc919dee7888054c02f817b3152a04afd52f63`
- Policy `1.1.0`：`746d91fdefde0648606d21ed8edd5b9ae4855611d45dd447da476a6a9d2475fa`
- Change Set `1.1.0`：`569dff0755adf7d9ff54021affa780b6d5e8c0fc947bd8ca31dbc41a87cec257`

## 安全邊界

分類完成不代表 Audit、Independent QA、Release、Canary、Paper 新風險或 Live 通過。
Issue #7 只能由 Independent Operational QA 與 Release Manager 驗收後評估關閉，Owner Agent 不得自行關閉。
Issue #7 本地記錄已更新，但本次環境無可用 GitHub Issue 寫入能力，因此維持原 Issue 並標示 `pending_comment`，不另開重複 Issue。

## 影響掃描

- 第一次掃描：
  `workspace/decision-impact-scans/artifact-lifecycle-inventory-and-deprecation-governance-20260731-initial.yaml`
- 同步後重掃：
  `workspace/decision-impact-scans/artifact-lifecycle-inventory-and-deprecation-governance-20260731-post-sync.yaml`
- 在 Audit、獨立 QA 與版本控制完成前維持 `approved_pending_propagation / blocked`。
