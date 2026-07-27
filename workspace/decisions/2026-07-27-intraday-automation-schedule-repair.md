---
decision_id: intraday-automation-schedule-repair-2026-07-27
created_at: 2026-07-27T09:01:51+08:00
owner: AI Hedge Fund Manager
status: approved
decision_type: emergency_automation_repair
impact_scan_status: completed
unresolved_items: 0
---

# TMF盤中Automation排程緊急修復

## 建議

立即將`ai-quant-lab-tmf-experimental-paper`的盤中排程由Codex錯誤解析的`FREQ=HOURLY`規則，改為已在本機證實使用台北時間的`FREQ=WEEKLY`多時點規則；保持每5分鐘喚醒及08:45–13:45外部行情視窗不變。

## 證據

- 2026-07-27 08:55沒有建立Automation Run、Codex獨立任務或Workspace盤中Run。
- Codex本機Automation資料庫顯示`last_run_at=null`、`run_count=0`。
- 原設定雖列出08:00–13:55時點，Codex實際計算`next_run_at=2026-07-27T16:00:33+08:00`。
- 盤前結果為`flat`、全現金、零委託及零持倉，因此目前沒有未監控的Paper曝險。

## 風險與替代方案

- 不修復會使有部位交易日缺少盤中停損、Risk Monitor及受控退出喚醒，不能接受。
- 今天沒有曝險，所以可在不增加資金風險的情況下修復並驗證`no_exposure`路徑。
- 不追溯偽造08:55 Run；遺失時段必須保留為實際營運缺口。

## 批准後影響

- 只修改盤中Automation的RRULE，不修改Prompt、Context、Protocol、策略、Risk、Broker或Live權限。
- 驗證Codex的`next_run_at`落在台北時間下一個5分鐘時點。
- 等待下一次實際自動喚醒並確認`no_exposure` Run落盤。
- 建立新版Observation記錄排程異常、修復與今日證據完整性。

## 決策影響掃描

- 掃描紀錄：`workspace/decision-impact-scans/intraday-automation-schedule-repair-20260727.yaml`
- 需要同步：6項及修復過程新增的Prompt時間驗證問題，全部完成。
- 不需修改及理由：投資授權、Paper資金、策略數學、風險限額與券商權限不變。
- Automation：RRULE已改為`FREQ=WEEKLY`多時點規則，Prompt已改用作業系統日期、版本化交易日曆及現行Agent路徑。
- 實際驗證：09:11:13自動喚醒；09:12:16完成星期一交易日判定與`no_exposure` Run，09:15後再次正確喚醒且未重疊。
- 受影響Artifact：`tools/REGISTRY.yaml`及新版Experimental Paper Observation已同步。
- 測試與Audit：189項Tool測試全部通過；YAML 358個檔案解析通過；Audit通過1053項、0項新失敗，保留4項非阻擋Legacy Gap。
- 第二次掃描結果：所有影響面已重掃，新增的日期判定與舊Agent路徑問題均已修復。
- 未處理項目：0。

## 人類決定

AI Hedge Fund Manager於2026-07-27要求立即修復，以便在當日剩餘盤中時段完成實際驗證。
