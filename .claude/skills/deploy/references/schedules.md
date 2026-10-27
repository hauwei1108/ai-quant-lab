# Paper 排程變更

Paper 的排程是 Paper 主機的 systemd timers，由 `internal/paperday` 從版本化的 day plan YAML 產生（`Plan.Timers()`），隨 Host 控制包（`scripts/build-host-control.py` 建置、`install-control` 安裝）帶到主機，不隨 Runtime 映像。新的 day plan 要同時更新 Host 控制包。排程是一項可驗證的營運能力，不是單一 timer 設定；timer `enabled`／`active` 或 Plan 雜湊一致，只代表設定狀態，不代表 Scheduler 已執行，也不代表投資流程、Paper 或 Live 已通過。

## 授權

- 新增或刪除排程，以及改變時間、頻率、Session、模型、推理強度、通知或權限範圍，都是 Owner 決定（`rules/decision-change-control.md`），先用 `plan-change` 提方案。Owner 在目前要求中已明確指定的範圍，視為該範圍的批准。
- 新增或移除 Session、改變交易時間或完成標準，屬平台範圍的變更：日盤、夜盤、跨午夜不能從單一 Task Context 推定其他 Session 不需要。
- 降低風險的暫停可以先做；恢復可能建立新風險的排程，仍要通過活動 Release 與對應的 Paper 入場檢查（`paper-ops`）。

## 事實來源

變更前讀：活動 Task Context、Automation Contract（`workspace/automation/contracts/`）、day plan（`workspace/automation/definitions/` 下的 `*day-plan*.yaml`；現行是 `paper-day-plan-3.0.0.yaml`，Trial 另有自己的 day plan），以及目前 timer 的實際狀態（`paper-status`）。

Day plan 決定：時區 `Asia/Taipei`、各階段的 `due_at`／`deadline_at`、session 開始與停損輪詢、主要歸零與獨立安全時間、安全截止、`missed_schedule_backfill`、安全終態不明時的處置與 watchdog 間隔。

## 設計原則

- 主要時點可以搭配一次重試，但重試不得做第二次投資決策、延長截止時間或重送狀態不明的券商委託。
- 強制歸零、獨立安全檢查與零曝險驗證是各自獨立的排程與紀錄，不相信前一個程序的文字結論。
- 跨午夜的夜盤收尾沿用原夜盤交易日的 Cycle，不以午夜後的曆日另開 Cycle。
- 沒有掛單也沒有部位時，曝險監控短路為無曝險，不空轉；有曝險時才持續輪詢。
- Watchdog 與重試的權限邊界以 `.claude/rules/paper-runtime.md`「Cycle 狀態語意」為準。
- 交易安全終態先封存；Memory、Audit、成本、研究與 Review 之後再做。
- 研究或 Shadow 排程使用獨立的研究 Context，不得取得 Portfolio、Risk、Broker、Paper 或 Live 能力。

## 變更步驟

1. 新增一個版本號更高的 day plan 檔，不就地修改已被綁定的版本。照既有 day plan 在 `.gitattributes` 加 `-text`，避免 Windows 換行改變雜湊。
2. 用 `git grep <舊 plan 路徑>` 找出所有綁定並一起更新：`internal/paperday/plan.go` 的路徑常數、`tools/ops/lib/daily_release.py`、`tools/REGISTRY.yaml` 的 `day_plan`／`day_plan_sha256` 與相關 Contract。重算所有受影響的 SHA-256。
3. 改 decision prompt（`workspace/automation/prompts/`）時同樣新增版本並更新綁定。Prompt 只描述 Agent 工作與安全流程，不放投資判斷；必須寫明逾時、缺證據、資料過期或控制面 `unknown` 時 fail closed，禁止補造歷史、直接 SQL、未批准的 Live、秘密與 `.env`。
4. 更新並執行 timer 產生測試：`go test ./internal/paperday/...`（`TestTimersAreRenderedFromPlan`），以及受影響的 `tests/cloud/test_deployment_contract.py`、`tests/cloud/test_agent_paper_operational_day.py` 與 `python -B scripts/check-paper.py --json`。
5. 依 Paper Release 發布（`/deploy`）。不在 Host 上手動改 timer。
6. 發布後用 `paper-status` 核對完整 timer set 的狀態與 service 結果。第一次真實觸發發生前，Scheduler 執行結果是 `not_observed`。

## 暫停、恢復與漏跑

- 暫停只影響未來觸發，不改寫過去的 Run；暫停可降低風險，但不代表歷史週期已完成。
- 恢復前檢查暫停期間錯過的關鍵時點。缺紀錄時記為 `operational_not_ready` 或 cash，不補造訊號或交易，不補跑錯過的時段。
- 超過盤前、進場、強制歸零或收盤截止後，只能 fail closed、取消、停損、降低部位或歸零。
- 計畫性暫停與同任務恢復依 `paper-ops`。

## 不可混淆的四層證據

| 層級 | 能證明 | 不能證明 |
|---|---|---|
| `configuration_verified` | Plan、Registry、Contract 與產生的 timers 一致 | Scheduler 已執行 |
| `runtime_verified` | 正式啟動、結束與 Readiness 紀錄存在 | 策略有 Edge |
| `transaction_safe` | 本次委託、部位與對帳安全 | 可以進 Live |
| `investment_validated` | 策略與 Paper 證據達門檻 | 自動取得 Live 授權 |

低層 Evidence 不得冒充高層 Evidence。

## 完成條件

全部成立才宣稱排程變更完成：

- Owner 的授權範圍與活動 Operating Scope 一致。
- Plan、Contract、Registry 與產生的 timers 一致，相關雜湊已更新。
- 測試與 Secret scan 通過。
- 新 Release 已發布，`paper-status` 顯示的 timer set 符合預期。
- Repository 的變更已 commit 並 push，本機與遠端 SHA 一致。

任一項未知時，回報已完成的層級、阻塞原因、安全終態與唯一的下一步，不說「排程已正常運作」。
