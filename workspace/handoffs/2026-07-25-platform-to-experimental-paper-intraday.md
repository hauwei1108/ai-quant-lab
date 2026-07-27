---
handoff_id: platform-to-experimental-paper-intraday-20260725
created_at: 2026-07-25T12:14:15+08:00
from: Platform Agent
to: AI Investment Team
status: completed
---

# 即時Experimental Paper能力交接

## 可直接使用

- Active Context：`experimental-paper-tmf-intraday:1.2.0`
- Active Protocol：`tmf-prior-day-carry-intraday-0.1.0-experimental-paper:4.0.0`
- Market：`contracts`、`quote`、`margin`
- Broker：即時Paper限價結算、停損監控、Risk拒絕退場、收盤歸零、快照及對帳
- Risk：Context雜湊綁定的非可覆寫盤中監控
- Report：確定性`live-readiness`
- Strategy：只接受已驗證Readiness Artifact的`recommend-live`

## 排程

- 盤前：台北工作日08:15
- 盤中：每5分鐘喚醒，只有08:45–13:45且存在submitted委託、成交或部位時才使用外部市場資料
- 盤後：台北工作日18:45

## 當前狀態

- 策略：Experimental Paper
- Live Readiness：`continue_paper`
- 正式委託：0
- 正式部位：0
- Live Broker出口：未建立
- Kill Switch：啟用

## 下一交易時段任務

1. 取得明確到期契約及Fresh Quote。
2. 驗證未觸及限價保持submitted、觸價才產生Paper fill。
3. 有部位時執行Risk Monitor；拒絕時只允許Paper Risk Exit降為零。
4. 收盤前後完成平倉、快照、對帳與不可變證據。
5. 盤後重新執行Live Readiness；未達標就繼續Paper，不得自行放寬條件。

## 外部阻擋

- Gmail插件安裝、OAuth與送達回執。
- 永豐TMF實際費率證據。
- 第一次Live的人類日期、資本、入金與Context批准。
