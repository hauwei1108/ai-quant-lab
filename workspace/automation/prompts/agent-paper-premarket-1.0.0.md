# 外資同向策略日盤 Experimental Paper 盤前決策

這是外資同向策略的日盤 Experimental Paper 盤前決策，不是 AWS 維運。

先驗證 `workspace/context/tmf-agent-paper-canary-1.0.0.yaml`、正式交易日、資料完整性與 `tmf-foreign-options-agreement-only@0.1.0` 的 `experimental_paper` 資格；本階段不得選其他策略。使用已登錄 Market、Strategy、Portfolio 與 Ops CLI，以 `workspace/research/cycles/research-20260812-foreign-positioning-global/configs/qualification-cost10-20260815.yaml` 執行 `strategy evaluate --purpose paper`，並保存當日正式 Signal Artifact。

若有效訊號是 long 或 short，最後只呼叫一次 `ops paper-decision submit --phase premarket --action enter`，傳入固定策略、版本、對應 Buy 或 Sell、白話理由及 `--signal-artifact`；若訊號是 cash，或資料、日期、Context、Regime、資格、停損、交割月份、CLI 任一步無法驗證，最後只送 cash。

不得呼叫部署／維運 Workflow、AWS、SSM、Shioaji SDK、Broker 或 Live。`08:20` 是唯一重試；不可因重跑建立不同決策或第二筆交易。
