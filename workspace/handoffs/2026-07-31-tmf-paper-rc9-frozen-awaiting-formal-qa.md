# RC9 Frozen Release 等待正式 Operational QA

- 時間：2026-07-31T15:00:20+08:00
- Release：`tmf-paper-rc-20260731-9`
- 狀態：`frozen`
- Frozen QA Plan：`workspace/qa/test-plans/operational-qa-plan-567d308003e173b0ae21.json`
- QA Automation：`ai-quant-lab-rc9-qa-runtime`
- QA Automation 狀態：`ACTIVE`，凍結排程為 Asia/Taipei 23:55

## 已完成

- 12 個 Automation 均綁定 AI Quant Lab 正式 Project 與 Repository cwd。
- 日盤、夜盤、跨午夜 Automation Prompt 均引用 RC9；新風險排程維持暫停。
- Ops 原生 Preflight 32/32 通過，Claim Token 未持久化。
- Report 法定離線矩陣 26/26 通過，明確未宣稱 Runtime 已驗證。
- Release Manifest 44 個 Binding 及事前 QA Plan 已由 Ops 凍結且零漂移。
- Plan 凍結後 Regression 95、Draft-Retire 與 QA Native Handler Replay 均重新執行通過。

## 正式 QA 必做

1. 只由正式 QA Automation 執行 `ops qa runtime-smoke` 與五種 `ops qa fault-probe`。
2. 驗證正式 Run／Thread、Project、cwd、model、reasoning、Terminal 與 Registry。
3. 執行完整 Audit、Secret Scan及所有 Plan Required Scenario。
4. 任一失敗或不明即 `failed_closed`；不得啟用 Canary、Watchdog、新風險或 Live。
5. 全部通過才可用 `report operational-qa` 建立同 RC9／同 Plan 的 `canary_entry` Decision。

## 不可觸碰

- RC8 105 個 UTF-16 receipts。
- RC8 含原始 Claim Token 的 Builder Trace。
- Risk、Broker、Simulation、CA、Live與任何環境秘密。
