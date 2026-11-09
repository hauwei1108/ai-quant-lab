---
name: triage-alert
description: 告警、Incident、異常 Email、排程漏跑或重複、逾時、Runtime 中斷或狀態不明時使用：先定台北現在時間與事件先後，再判斷交易安全影響。
effort: xhigh
allowed-tools:
  - Bash(python -I -B "${CLAUDE_SKILL_DIR}/scripts/taipei_now.py")
  - Bash(python -I -B .claude/skills/triage-alert/scripts/taipei_now.py)
---

# 告警分流

## 現在時間

!`python -I -B "${CLAUDE_SKILL_DIR}/scripts/taipei_now.py"`

上面的 `analysis_as_of` 就是本次分析的基準時間。若沒有出現，在 Repository 根目錄執行 `python -I -B .claude/skills/triage-alert/scripts/taipei_now.py`；仍取不到時，`analysis_as_of` 記為 `UNKNOWN`。

時間序列還沒釐清時，停止新風險、取消、停損、降低部位與 Kill Switch 照樣先做，事後補時間線。

## 步驟

1. 讀原始 Evidence：主機 `/var/lib/aiql-host/alerts/` 的告警檔（`severity` info／attention／failure；`category` external／data／program／none；失敗時附當日 `control_failures`，同 `timeline <日期>/control`）、`journalctl -t aiql-alert -p err`、SQLite 時間線事件。不只看檔名或時間戳。主機狀態與時間線由 Owner 在主機執行 `sudo aiql-agent-paper status` 與 `sudo aiql-agent-paper timeline <YYYY-MM-DD>` 取得（依 `next_offset` 以 `YYYY-MM-DD/OFFSET` 續讀到 null；`YYYY-MM-DD/report` 會查券商並追加 SQLite，分流時不用；見 `paper-status`）。
2. 逐一擷取 Evidence 中實際存在的時間：`occurred_at`、`observed_at`、`received_at`、`created_at`、`sent_at`、`connector_accepted_at`、`scheduled_at`、`started_at`、`completed_at`。缺少的不補造。
3. 驗證每個時間的時區。夜盤 00:00–05:00 同時寫出對應的前一交易日與 Session 邊界。本機時鐘或來源時間戳異常時明確標示，不用推測校正。
4. 以 `analysis_as_of` 比較每件事，分成 `historical`、`in_progress`、`future_scheduled`、`unknown`。只有已驗證實際啟動的排程（service 有啟動紀錄）才是 `in_progress`；只有 timer 時間或預定時間的一律是 `future_scheduled`。
5. 建立事件時間線：預定時間、service 啟動、各階段事件、結束結果與 exit code、告警、現在時間。
6. 判斷曝險：有沒有 submitted 委託、非零部位或狀態不明的曝險。本 skill 不呼叫 Broker；Paper timers 已安全暫停時，請 Owner 在主機執行 `sudo aiql-agent-paper recovery-status` 查零部位、零掛單、零未知委託。
7. 分開寫直接事實、可能影響、根因假設與下一步。根因必須有可驗證的 Evidence；時區差、Scheduler 故障、程式缺陷或外部服務問題都不得用猜的。不得用告警建立時間代替事件發生時間。
8. 缺啟動紀錄、缺結束結果、Dependency 失敗或安全終態不明時，維持停止新風險，不解除 Paper 暫停。

## Fail-closed

- 時間、時區、交易日映射或實際執行狀態無法驗證時，時間序列結論是 `unknown`。
- `unknown` 只能用來降低風險。不得據此增加風險、恢復交易、解除 Kill Switch 或 Recovery Gate、改寫策略，或宣稱根因已確認。
- 分流本身不授予任何投資、Risk、Broker 或 Live 權限。

## 降低風險的正式路徑

- 委託狀態不明：只做 Status 與 Reconcile。
- Paper 安全收尾：Owner 在主機執行 `sudo aiql-agent-paper safe-close`（取消、歸零、對帳後停用交易 timers）或 `sudo aiql-agent-paper deactivate`；主機的 watchdog 與 failure-safety 服務不等任何人自行降低風險。
- Replay 殘留掛單：Owner 在主機執行 `sudo aiql-agent-paper recovery-order <client_order_id>`，只會取消該單。
- 這些動作不等 Audit、成本或 Email 問題處理完。
- Host 容器 Watchdog 只能偵測、以同一 exact digest 重建 Paper 容器與告警；ops 週期 Watchdog 只標記與告警（兩者的邊界見 `.claude/rules/paper-runtime.md`）。分流流程不得啟動投資 Agent、選策略、呼叫 Risk、存取秘密、重送委託或建立新風險。
- 清除 Recovery Gate（`complete-recovery`）不屬於分流；Agent 只在 `recovery-status` 顯示 0 部位、0 活動／未知委託且對帳成功時經指令單執行，並回報原因與結果（`workspace/decisions/2026-10-28-agent-host-commands.md` 第 6 項）。
- 正式告警由 Go 控制面寫成去識別的本機告警檔（`/var/lib/aiql-host/alerts/`）與 journal 行，容器在跑時另在 Runtime SQLite 留 `local_recorded` 回執；分流不從本機或 Connector 補寄。通知 Connector 的重寄與更正規則以 `.claude/rules/tools-cli.md`「通知」為準。

## 修復之後

修復、重跑相關測試與演練、恢復 Paper 及完成回報，依 `paper-ops`。只有重大權限、外部契約或部署變更，才依 `rules/decision-change-control.md` 建立 Decision。

## 回報

先寫結論，再列：

- `analysis_as_of`
- 已驗證的歷史事件，附比較過的時間欄位與交易日／Session 映射
- 目前狀態
- 未來排程
- `unknown` 項目與其他未知事項
- 各分類對交易與風控的實際影響

有 Decision、Handoff 或報告產物時，把同樣欄位寫進去；沒有產物時，在回報中明示。回報不含 Access Key、秘密、帳號、收件地址或未去識別的原始 Evidence。
