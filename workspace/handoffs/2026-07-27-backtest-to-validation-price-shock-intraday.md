---
handoff_id: backtest-to-validation-price-shock-intraday-20260727
task_id: research-20260727-price-shock-intraday
cycle_date: 2026-07-27
created_at: 2026-07-27T13:36:00+08:00
from_agent: Backtest Agent
to_agent: Validation Agent
status: exploratory_evidence_ready
requires_human_approval: false
---

# TMF 價格衝擊日內反轉回測交接

## 事前治理

- Candidate：`tmf-prior-day-price-shock-intraday-reversal 0.1.0`。
- Hypothesis Fingerprint：`80ce046c65edb49224ef17006d4976c27da78d6614537051be67f260e35241ec`。
- Candidate、適用 Regime、基準參數、成本壓力與三個單因子鄰域均在任何新 Engine 回測前凍結。
- 歷史資料截至 2026-07-24 已被研究團隊看過，只能作探索，禁止宣稱獨立 OOS 或直接取得 Live 資格。

## 結果

| 版本 | Run | 總報酬 | Sharpe | 最大回撤 | 往返 |
|---|---|---:|---:|---:|---:|
| Baseline | `bt-f33c6d53a01c2dba0571` | +12.52% | 1.389 | -3.54% | 30 |
| 每邊8點成本 | `bt-61455dc1eeb47a362fb8` | +11.77% | 1.318 | -3.57% | 30 |
| Shock 90% | `bt-17e4a1648957cdc6d089` | +9.73% | 1.284 | -2.64% | 25 |
| Reference 63 | `bt-086a0342cd64dad5aa1d` | +9.69% | 1.285 | -2.64% | 23 |
| TR／ATR 1.25 | `bt-1feb56f2dd075c45aa79` | +11.44% | 1.289 | -3.54% | 24 |

Baseline 有 12 筆多單、18 筆空單，兩方向損益皆為正；160 筆適用 Regime 觀察。禁止 Regime、uncertain、到期不安全、隔夜、收盤未平倉及持有契約缺價曝險均為 0。

## Backtest Agent 結論

- Baseline 全部硬門檻通過。
- 成本加倍後仍為正。
- 四個事前結構版本 4/4 為正，高於 3/4 門檻。
- 結論為`exploratory_passed_for_experimental_paper_gate_assessment`，不是正式歷史 Validation。
- Validation Agent 應繼續檢查 20 萬元帳戶風險、確定性 Runtime 與 Paper Broker 營運閘門；不得調參。

