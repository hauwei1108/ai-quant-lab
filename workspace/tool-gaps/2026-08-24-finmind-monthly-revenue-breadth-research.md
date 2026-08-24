---
gap_id: finmind-monthly-revenue-breadth-research
created_at: 2026-08-24T09:39:27+08:00
reported_by: Research Agent
workflow: research-20260824-finmind-monthly-revenue-deterioration
step: research_only_data_contract_precheck
status: closed_provider_contract_insufficient
---

# FinMind 月營收轉弱擴散研究能力

## 研究需要的能力

Market CLI 需以唯讀方式登錄 FinMind 月營收資料，保存不可變 Snapshot，並驗證每筆資料可用於決策的
真實公告日期。研究只聚合四位數台灣證券中「月營收年增率轉弱」的公司比例，供 Bear Regime、最多
持有十個交易日的 TX 探索使用。

## 現有能力為何不能代替

目前 Market CLI 與 `tools/REGISTRY.yaml` 沒有月營收資料契約。既有股票價格、法人買賣、融資、借券、
當沖、成交集中度及期貨／選擇權部位都是不同資訊來源，不能用來冒充公司基本面公告。直接呼叫
FinMind API 會繞過 Repository 的不可變資料、公告日期及完整性檢查，因此禁止。

## 建議的最小範圍

只新增 Market CLI 的研究唯讀資料入口、公告日期 fail-closed 驗證、不可變 Snapshot 與公開契約測試。
資料契約通過後，再由獨立研究批次事前固定 Signal、Coverage、成本及樣本切分。不得新增 Strategy
Signal、Paper、Risk、Broker、Automation、AWS Runtime、部署或 Live 能力。

## 停止條件

- Provider 無法提供可驗證的實際公告日期。
- 歷史資料不足以形成兩段近期窗口與最後未看樣本。
- 需要猜測、回填或以營收所屬月份月底冒充公告日期。

上述任一條成立時，這個研究方向在看績效前停止。

## Resolution

使用者選擇 A，批准最小唯讀 Market CLI seam；但實作前查核 FinMind 官方資料契約，確認
`create_time` 到 2026-05-22 才新增，舊歷史資料為空字串。`date` 是月營收資料月份索引，不能證明
每家公司當時的實際公告日。因事前停止條件已成立，本次不新增 CLI、不下載資料、不產生績效，研究
以 `data_contract_lookahead_risk` 結束。未實作的工具範圍不保留空殼或相容介面。
