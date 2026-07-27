---
handoff_id: platform-to-research-price-shock-engine-20260727
task_id: autonomous-strategy-research
cycle_date: 2026-07-27
created_at: 2026-07-27T13:23:26+08:00
from_agent: Platform Tool Agent
to_agent: Research Agent
status: ready_for_governed_research
requires_human_approval: false
---

# 價格衝擊日內反轉 Engine 已可供受治理研究

## 使用的資料與 Tool

- Engine：`tx-prior-day-price-shock-intraday-reversal`
- Engine Version：`1.17.0`
- CLI：`backtest run`、`backtest signal`、`strategy register`、`strategy evaluate`
- Market Input：Market Tool 已驗證的 FinMind `TaiwanFuturesDaily` Artifact
- Product Spec：版本化 TX／TMF 月契約規格
- Regime：版本化歷史 trailing-only Regime 證據
- Repository Audit：`reports/audit/2026-07-27/audit-dbca95e6dadb.json`

## 結論與證據

- 價格方向固定使用訊號日明確 near 契約 `close / open - 1`。
- 真實波幅固定使用同一明確契約的 high、low 與訊號日前最後已知 close。
- 衝擊分位與 ATR 參考分布都排除訊號當日與未來資料。
- 正衝擊映射次日日盤空單，負衝擊映射次日日盤多單。
- 執行契約改變或到期不安全時維持現金；有效部位缺少執行日 open／close 時建立 Failed Run。
- 每個執行日收盤後部位固定為零；沒有隔夜或週末曝險。
- 197 項 Tool 測試全數通過；Repository Audit 為 1084 項檢查、0 項阻斷失敗。

## 風險與假設

- Engine 只做確定性計算，不選策略、不調參、不配置資金、不建立委託。
- 日線 open／close 不等於保證成交價；成本、滑價、帳戶風險與 Paper Broker 仍須另行通過 Gate。
- 研究團隊已看過既有歷史結果；新 Candidate 重用相同歷史時只能是 `exploratory_only` 或 `prospective_required`，不得宣稱獨立樣本外驗證。
- 現行 `tmf-prior-day-carry-intraday` Experimental Paper、Context、Risk、Broker 與 Automation 均未改變。

## 未完成事項

- 尚未建立新 Research Cycle、Candidate、Config、Backtest Run 或 Validation。
- 尚未證明此策略有正向優勢、足夠活動、成本韌性、帳戶適配性或 Experimental Paper 資格。

## 接收者下一步

1. 依 Research Context 建立知識截止與 Memory Recall。
2. 在查看新回測前，事前凍結最多 2 個正式 Candidate；本輪建議先選 1 個價格衝擊 Candidate。
3. 登錄 Schema v4 Candidate 與固定 Config。
4. 先跑基準回測，再由 Backtest Agent 與 Validation Agent依 Gate判斷，不得因結果改寫原假設。
