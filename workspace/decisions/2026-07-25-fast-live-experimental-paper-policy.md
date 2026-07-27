---
decision_id: fast-live-experimental-paper-policy-2026-07-25
created_at: 2026-07-25T10:30:00+08:00
owner: AI Hedge Fund Manager
status: approved
decision_type: paper_and_live_readiness_governance
---

# 快速推進 Live 與 Experimental Paper 決策

## 決定

依使用者選擇的 1A、2A、3A、4C、5A、6D、7A、8A、9A、10A、11A、12A，採用 Agent 高自主的 Experimental Paper 與 Live Evidence Sufficiency：

- 通過固定 Tool Gate 後，由 Agent 自主啟用、暫停、替換及淘汰 Experimental Paper 策略。
- 不設定進 Paper 或提出第一次 Live 建議的固定天數與固定交易筆數。
- Validation Agent 與 Portfolio Agent逐次依策略、成交、風控、對帳、通知及帳戶證據判斷。
- 一旦證據充分，立即向人類提出第一次 Live 批准，不額外等待。
- 第一次 Live、實際入金、提高硬風險上限、新資產類別及重大異常後重啟仍須人類批准。
- Gmail OAuth Connector 為主要異常通知管道；連線完成前使用 Codex 與 Outbox，且不得宣稱 Email 已送達。

## 不變的安全界線

- 初始參考資本為新台幣 20 萬元。
- 單筆最大預定損失 4,000 元，Agent 正常目標 3,000 元。
- 單日新風險停止線 10,000 元、強制暫停線 15,000 元、重大異常線 20,000 元。
- 高水位回撤 20,000 元警告、30,000 元降風險、40,000 元硬停止。
- 保證金使用率硬上限 40%，正常目標 30%。
- 單筆與總部位均最多一口。
- Risk Tool 拒絕不可覆寫；Broker Tool 是唯一交易出口。

## 取代範圍

舊 TMF 前瞻協議的 252 個完整交易日與 20 筆往返，改為長期研究參考，不再是 Experimental Paper 或第一次 Live 的硬門檻。舊檔保留，不覆寫歷史。

