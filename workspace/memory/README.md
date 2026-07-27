# 組織記憶工作區

Memory Agent 只透過 Memory CLI 管理本目錄；不得手動把對話摘要當成正式記憶。

- `indexes/<YYYY-MM-DD>/`：依知識截止時間建立的不可變來源索引
- `recalls/<YYYY-MM-DD>/`：每次 Agent 實際召回的來源與查詢條件
- `lessons/proposed/`：已綁定來源但尚未取得治理效力的教訓候選

原始事實仍位於各自的 Decision、Handoff、Observation、Run、Report 與 Tool Evidence 路徑。本目錄的 Artifact 不授予交易、風控、策略升級或 Live 權限。
