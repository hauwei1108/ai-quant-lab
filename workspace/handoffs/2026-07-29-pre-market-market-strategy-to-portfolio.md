---
handoff_id: pre-market-market-strategy-to-portfolio-20260729
task_id: experimental-paper-tmf-intraday
cycle_date: 2026-07-29
created_at: 2026-07-29T08:45:05+08:00
from_agent: Market Agent／Strategy Runtime Agent
to_agent: Portfolio Agent
status: completed
requires_human_approval: false
---

# TMF雙策略盤前Market與Signal交接

## 使用的資料與 Tool

- Market Summary：`workspace/runs/evidence/2026-07-29-tmf-experimental-paper-pre-market-summary.json`，SHA-256 `75f7903495adad6fac00a45c0edadcc1bc5083c3a246d80d700b6da280a76eb3`。
- Market Indicators：`workspace/runs/evidence/2026-07-29-tmf-experimental-paper-pre-market-indicators.json`，SHA-256 `a209fbf178e9f4d32ab5eebe481f820cac2aa03d38f47caa667e77d57fb32fb7`。
- Market Regime：`workspace/market-regimes/2026-07-28/regime-tmf-20260728-bull-high.json`，SHA-256 `3ee2f0154e76bbd9729067faf94f25848d3288fd23d69f63fdcb6439179558c9`。
- Carry Signal：`workspace/signals/2026-07-28/sig-4eefa9be342af2453583.json`，SHA-256 `4d543056c6950d731376006f220aa169531f2aa07a159d41d0b607baf5c7afa3`。
- Price Shock Signal：`workspace/signals/2026-07-28/sig-2b3ded8989d9dc4e1e0d.json`，SHA-256 `e4610c62dad558563b3c51d9334cc687c9dbb0f5979365ab1031b5bfa2f75b62`。

## 結論與證據

- 最新完整日盤為2026-07-28；收盤41,603高於SMA120 39,350.475，60日報酬5.70%；20日年化波動39.58%高於70百分位29.66%，故為`Bull × High`、信心0.95。
- 兩個策略均維持`experimental_paper`與`portfolio_eligible=true`。
- Carry Signal為`flat`，Price Shock Signal為`long`；依固定`agreement_then_cash`規則選擇Price Shock，不使用實現損益作選擇依據。

## 風險與假設

- 高波動Regime不提供越過Risk Tool的權限；最多一口與損失上限仍須在Portfolio及Risk各自驗證。

## 接收者下一步

- Portfolio Agent建立一次Alignment與一次不可變Portfolio決定；提案須為明確TMF契約、LMT、ROD與保護停損。
