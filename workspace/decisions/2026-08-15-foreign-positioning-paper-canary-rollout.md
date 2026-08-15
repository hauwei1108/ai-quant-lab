---
decision_id: foreign-positioning-paper-canary-rollout-2026-08-15
created_at: 2026-08-15T19:45:01+08:00
owner: human
status: approved_for_implementation_pending_operational_release
decision_type: paper_runtime_schedule_and_risk_scope
impact_scan_status: completed
decision_source: conversation_grill
exact_human_answer: A
replaces_current_truth: agent-directed-daily-paper-2026-08-14
affected_scope:
  - tmf-foreign-options-agreement-only 0.1.0
  - TMF day-session Experimental Paper
  - Agent Paper premarket and intraday schedules
  - AWS simulation-only Paper runtime
out_of_scope:
  - other strategies
  - night session
  - Live
  - deposits or risk-limit increases
---

# 外資同向策略分階段 Paper 上線

## 決定

第一階段只讓 `tmf-foreign-options-agreement-only@0.1.0` 進行日盤 Experimental Paper。夜盤策略與其他候選均不共用這個觀察期；日盤流程連續三個正式交易日完整後，再另行評估第二階段。

## 每日流程

1. 08:15 由 Agent 產生當日策略訊號，08:20 是唯一重試。資料、資格或訊號不完整時保持現金。
2. AWS 於 08:30 收取決策，但不立即進場。
3. 08:46 第一根一分鐘 K 棒完成後，Runtime 檢查方向性跳空與交割月份；08:47 才能以 08:46 收盤價掛一口 TMF 限價當日單。
4. 11:00 由 Agent 做盤中確認，11:03 是唯一重試。本階段只能續抱或退出，不得換策略或新增第二筆風險。
5. 策略停損自 08:47 起生效。13:45 正常強制歸零；13:46 獨立安全程序取消未成交進場單並處理任何殘留模擬部位。
6. 連續三個正式交易日均完成盤中重檢、13:45 歸零與外部對帳，且期間至少有一筆模擬成交後，自動暫停 Canary。

## 安全邊界

- 只限 Shioaji simulation，不得存取 Live 交易能力。
- 最多一口 TMF；每筆計畫損失含成本不得超過新臺幣 4,000 元。
- 進場只可使用已完成的 08:46 資料與限價當日單；未成交可取消，不把掛單誤算成成交。
- 策略、訊號、交割月份、跳空門檻、停損距離、程式映像與三份排程 Definition 都必須以 SHA-256 固定。
- Risk 拒絕不可覆寫；Broker 狀態不明時先查詢與對帳，不得盲目重送。
- 正式 Codex Automation、AWS timers、限時 Runtime Context 與獨立 Operational QA 缺一不可；缺少時維持停用。

## 回復

暫停兩個 Codex Automations、停用三個 AWS timers、取消未成交模擬委託、歸零並對帳。Live 永遠不在本決定的回復或啟用範圍內。
