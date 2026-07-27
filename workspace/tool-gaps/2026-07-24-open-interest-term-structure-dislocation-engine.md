---
tool_gap_id: open-interest-term-structure-dislocation-engine-20260724
created_at: 2026-07-24T20:34:00+08:00
reported_by: Research Agent
task_id: autonomous-strategy-research
status: deferred_not_required_for_first_paper
severity: optional_research
---

# 缺少近次月未平倉量異常期限結構 Engine

## 缺少能力

目前已登錄的期限結構 Engine 只執行曲線分位、流動性、到期安全與既定持倉規則，無法把「近月／次近月未平倉量比例的一日異常」作為可稽核、無未來資訊的訊號條件。

## 所需 CLI 契約

- 已登錄的獨立 `engine_id`，讀取日盤近月／次近月未平倉量、成交量與結算價。
- Config 必須凍結未平倉量比例、變動視窗、z 分數門檻、曲線分位、退出條件、成本與到期安全距離。
- 每個訊號日只用當日及以前資料計算比例變動與參考分布；保存兩腿選約、未平倉量、訊號、明確持有近月契約、退出原因與禁止／uncertain Regime 零曝險證據。
- 缺少任一持有契約價格、未平倉量或可驗證日曆時 fail-closed，產生無績效的完整性失敗 Run。

## 邊界與下一步

本週期不建立 Candidate、不建立 Config、不執行 Backtest。若人類另行批准平台開發，必須先定義並測試上述 CLI 契約；完成後再以新週期重新提出 Idea，且舊歷史資料僅能作探索用途，必須保留前瞻證據要求。

## 2026-07-25 優先級決定

此能力不屬於第一批Paper候選的必要條件，暫緩開發。現階段已有隔夜Carry前瞻路徑與零隔夜的TMF日內Carry前瞻路徑；繼續增加未平倉量Engine只會擴大同一歷史資料上的研究試驗數，不能縮短既有前瞻證據時間。

未來若重新啟動，必須建立新的研究週期、揭露額外試驗數並保留`prospective_required`，不得追溯修改目前兩條協議。
