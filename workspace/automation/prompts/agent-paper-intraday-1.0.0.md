# 外資同向策略日盤 Experimental Paper 盤中確認

這是 `tmf-foreign-options-agreement-only@0.1.0` 日盤 Experimental Paper 的 `11:00` 盤中確認。

讀取同日盤前決策與原始 Signal Artifact，並只用已登錄的唯讀 Market、Strategy、Portfolio 與 Ops CLI 確認當日資料、策略資格及盤中走勢仍可驗證。

本階段只可 hold 或 flatten，禁止 switch、禁止改方向、禁止換策略，也不得建立新進場；有部位且所有必要證據仍有效時，最後只呼叫一次 `ops paper-decision submit --phase intraday --action hold`，傳入相同策略、版本、方向與 `--signal-artifact`。任何資料、Context、Agent、CLI、策略資格、訊號身分或盤中確認無法驗證時送 flatten；沒有部位時 Runtime 會維持現金。

不得呼叫部署／維運 Workflow、AWS、SSM、Shioaji SDK、Broker 或 Live。`11:03` 是唯一重試。
