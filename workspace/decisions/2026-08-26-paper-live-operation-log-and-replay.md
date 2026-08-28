---
decision_schema_version: 1
decision_id: paper-live-operation-log-and-replay-20260826
created_at: 2026-08-26T09:05:00+08:00
clarified_at: 2026-08-26T10:10:00+08:00
owner: AI Hedge Fund Manager
status: approved
impact_scan_status: completed
unresolved_items: 0
decision_type: shared_runtime_observation_seam_and_bounded_simulation_replay
decision_source: 使用者逐項決定 Paper 與未來 Live 的旁路 Log、90 天詳細保留、單日時間線，以及隔離但可送 Simulation 委託的手動 Replay；並明確澄清 Replay 不需等待固定時鐘，只需正式 Runtime 已 safe-close、零部位且排程安全暫停
refines:
  - agent-paper-operating-day-module-20260824
authority_effect: none
risk_approval: false
execution_authorization: unchanged_simulation_only
paper_expansion_permitted: false
live_effect: none
---

# Paper／Live Operation Log and Simulation Replay

## Human Decision

1. Paper 與未來 Live 從當日決策開始，到收盤歸零及外部對帳完成，都使用同一個結構化 Operation Log Interface。
2. Operation Log 只能旁路觀察；寫入成功、失敗或 CloudWatch 不可用都不得改變 Agent、Risk、Broker、Execution、取消、停損、歸零或對帳結果。
3. 永久交易 Evidence 仍由既有 append-only SQLite 主帳本承擔。旁路 Log 使用獨立 SQLite，詳細去敏診斷 Log 送 CloudWatch 保留 90 天。
4. 永久或詳細 Log 都不得保存隱藏推理、Secret 值、完整帳號、原始券商識別資料或未去敏 Prompt／Response；保存 Prompt 版本與 SHA、模型、工具呼叫、最終決策、白話理由、耗時、固定 Stage 與 Error Code。
5. 提供依 mode 與 trading date 查詢的單日時間線 Interface，讓人類不必人工拼接 SQLite、systemd 與 CloudWatch。
6. systemd 外層包裝程式另以 `wrapper_log_schema_version: 1` 在 CloudWatch 獨立記錄服務完成狀態、原始退出碼與可供至少一次傳送去重的 Batch ID；它不把 canonical Operation Log SQLite 的任何 Stage 宣稱為該退出狀態的原因。Capture 只以唯讀方式鏡像 Asia／Taipei 同一交易日內已去敏且再次套用欄位白名單的 SQLite 事件，外層結果與 Stage 時間線只能依日期、時間與 Event ID 分開查閱；沒有精確綁定時因果關係是 `UNKNOWN`。包裝程式本身不保存 stdout／stderr，這項旁路診斷不冒充正式 Operation Log schema 或 append-only SQLite 交易 Evidence，且任何記錄失敗不得改變被包裝命令的結果。
7. 提供不依賴排程或固定時鐘的手動 Replay。Replay 使用獨立 Cycle、SQLite 與委託編號，標示 `replay=true`，可走 Simulation Risk／Broker／Status／Reconcile，但不得污染正式 Paper Evidence、不得取得 Live 權限。正式 Runtime 已 safe-close、四個 timers 安全暫停、活動 Context 移除且正式部位為零時即可執行。
8. Replay 無法證明正式部位為零、與營運 Cycle 隔離或完成強制取消／歸零／對帳時，拒絕執行；這項限制只屬 Replay，不改變正式 Paper／Live 邏輯。

## Bounded Impact Check

- 權限與資金：不入金、不啟用 Live、不增加口數或損失上限。
- Risk／Broker／Execution：正式 caller 行為不變；Replay 只用 Simulation 並以獨立 ID 完成風險降低收尾。
- Runtime／CLI：新增 Operation Log 與 Timeline／Replay Interface；現行 `paper-day` 為唯一 Runtime 入口。
- 部署與排程：不改既有四個正式 timers；Replay 只能手動觸發。
- Secret／資料：所有 Adapter 在寫出前去敏；CloudWatch retention 由 30 天改為 90 天。

## Completion

- Paper 主要 Stage 的 started／succeeded／failed／skipped 事件可依交易日重建。
- 每個 failed 事件包含固定 Stage 與 Error Code，不再只顯示「Session failed」。
- Paper／Live 格式與去敏測試通過；Live 保持未啟用，只以 fixture 驗證格式。
- 隔離 Replay 可重現 2026-08-26 進場失敗 seam，並證明零 Live 效果及最終零部位。
