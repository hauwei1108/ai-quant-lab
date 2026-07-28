# 夜盤Automation直接綁定更新授權

## 決定

- 決定來源：AI Hedge Fund Manager明確指示。
- 決定時間：2026-07-28。
- 授權內容：有需要時可直接修改既有Codex Automation排程檔；本次先將仍綁定夜盤舊設定的活動排程全部更新，後續Handler不可用時可依受控規則作必要備援。
- 使用範圍：既有Automation已批准綁定的同步，以及依既有Workflow與可驗證曝險狀態切換`ACTIVE／PAUSED`。
- 不擴張事項：不新增或刪除排程、不改執行時間／頻率、不改模型／推理強度／環境／通知、不開Live、不改真實資金或券商權限；這些仍須另行明確授權。
- 狀態：approved
- impact_scan_status：completed

## 初始影響掃描

| 影響面 | 狀態 | 處置 |
|---|---|---|
| 五個夜盤Automation Prompt | 待更新 | 換成Context 1.1.0、Protocol 1.1.0及現行Fingerprint |
| Automation持續備援治理 | 待建立 | Tool優先，Handler不可用時才依受控程序直接修改 |
| Automation狀態與排程 | 不變 | 保留原ACTIVE／PAUSED、時間、模型與通知政策 |
| 夜盤Workflow | 已是新版 | 驗證無舊活動綁定 |
| Tool Registry | 待更新 | 寫入實際新版綁定及Automation檔SHA-256 |
| Automation傳播Tool Gap | 待關閉 | 記錄人類直接授權與實際驗證 |
| 歷史Evidence | 不修改 | 舊Context、Protocol、Run、Checkpoint、Incident及Live Readiness保留歷史真相 |
| 新增風險 | 同步前禁止 | 直到固定點重掃未處理項目為零 |
| 測試與Audit | 待執行 | 驗證TOML、YAML／JSON、Prompt綁定及Repository Audit |

初始未處理項目：6

## 最終影響重掃

| 影響面 | 最終狀態 | 驗證 |
|---|---|---|
| 五個夜盤Automation Prompt | 已完成 | 全部綁定Context 1.1.0、Protocol 1.1.0與現行Fingerprint |
| Automation持續備援治理 | 已完成 | `rules/automation-change-control.md`及日／夜Workflow已同步 |
| Automation狀態與排程 | 未改變 | 四個ACTIVE、一個PAUSED；時間、模型、推理強度及通知政策保持不變 |
| Automation更新時間 | 已完成 | 五個設定的`updated_at`同步為本次變更時間 |
| 夜盤Workflow | 已一致 | 無活動舊版綁定 |
| Tool Registry | 已完成 | 五個實際Automation SHA-256逐一一致 |
| Automation傳播Tool Gap | 已關閉 | 使用者明確授權直接更新既有排程檔 |
| Engine Fingerprint | 已確認 | `9b6f2bff...`重算一致 |
| Report測試 | 已通過 | 34項 |
| Strategy測試 | 已通過 | 24項 |
| Repository Audit | 已通過 | 1432項檢查、0項新失敗 |
| 歷史Evidence | 保持不變 | 舊Context／Protocol及其Run、Checkpoint、Incident、Outbox、Qualification仍保存歷史真相 |
| Live與真實資金 | 未改變 | Live關閉、real capital禁止 |

## 舊設定掃描判定

活動Automation與Registry中的舊綁定已歸零。Repository仍可搜尋到舊版本，僅限：

- 舊版Context、Protocol與Qualification本體；
- 新版Artifact的`supersedes`或`prior_fingerprint`來源鏈；
- 已完成的Run、Checkpoint、Incident、Handoff、Decision Impact Scan、Memory Index、Outbox及Live Readiness Evidence。

上述均為不可變歷史證據，不得改寫成新版，否則會破壞既有SHA-256與稽核真相。

最終未處理項目：0
