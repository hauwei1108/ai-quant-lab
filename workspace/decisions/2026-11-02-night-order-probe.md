---
decision_schema_version: 1
decision_id: night-order-probe-20261102
date: 2026-11-02
owner: Repository Owner
status: approved_for_implementation_disabled_until_release
decision_source: On 2026-11-02 11:22 Taipei the Owner chose「先實測永豐模擬夜間下單」on the decision card「N1 在 Paper 夜裡下不了單，要怎麼處理？」(consequence shown: change the broker time limit through a PR, send one test order on one night, then decide N1). Takes effect only when the Owner merges the PR that carries the probe and the host switch is done with the Owner's go-ahead.
authority_effect: adds_one_shot_simulation_night_probe_host_action
investment_decision: false
risk_approval: false
execution_authorization: false
live_effect: none
---

# 實測永豐模擬環境夜間收單

## 背景

N1（夜盤美股開盤後順勢）在 22:31／23:31 進場，但 Broker Tool 的模擬下單只開放平日 08:00–20:00，夜間送單會被拒，Go 端會把它當成委託狀態不明而上鎖（issue #245）。永豐文件的 08:00–20:00 是「測試報告服務」時間，沒寫模擬環境夜間是否收單。

## Owner 決定（2026-11-02）

先用一次性的主機動作 `night-probe` 實測，再決定 N1 怎麼進 Paper。

- 只在平日夜盤 20:00–04:30（台北）、Paper 沒有部位與未完成委託時執行。
- 送一張 TMF 一口買單，價格設在跌停價、IOC：不會成交、不留掛單、不建部位。
- 主機動作持有 Paper 的 runtime 與安全鎖，自寫測試 Context，Recovery Gate 存在時拒絕；同一分鐘編號不重送，結果不明時之後的探測一律拒絕。
- 不改 Paper 策略、Risk 上限或 Paper 夜間下單規則；N1 准入另行處理。Live 不受影響。
