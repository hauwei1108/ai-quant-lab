---
tool_gap_id: live-execution-human-approval-20260725
created_at: 2026-07-25T12:10:00+08:00
owner: Execution Agent
status: waiting_human_and_external_gates
severity: blocking_live
workflow: workflows/live/readiness.md
---

# 首次Live Context、入金與正式Execution出口

## 已完成的安全前置

- Experimental Paper、即時行情、Risk Monitor、保護停損、Risk拒絕受控退出與對帳CLI已就緒。
- Live Readiness及`live_eligible`建議鏈為確定性、全證據SHA-256綁定。
- 正式Broker Kill Switch保持啟用，CLI沒有Agent自行停用能力。
- Broker正式環境目前只有唯讀帳務能力，沒有可被誤觸的正式下單命令。

## 必須先完成

1. 下一個實際日盤的fresh Quote、盤中Automation及完整Paper對帳證據。
2. 永豐TMF實際費率證據。
3. Gmail Connector OAuth與一筆告警送達回執。
4. 六個Live Evidence領域充分，`report live-readiness`輸出`recommend_first_live`。
5. `strategy recommend-live`把策略標為`live_eligible`。
6. 人類明確批准首次Live日期、實際入金、Live資本與一口上限。
7. 建立版本化Live Context；另以人類批准程序處理Kill Switch，不允許Agent自行解除。

只有以上全部完成後，才進入正式Execution Adapter實作與不送單的Preflight測試。此順序避免在尚未批准資金與日期前建立可被誤用的正式下單出口。
