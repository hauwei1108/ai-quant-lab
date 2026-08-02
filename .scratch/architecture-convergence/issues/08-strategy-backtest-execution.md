# 08 — 收斂 Strategy／Backtest Execution Seam

**What to build:** 將 strategy execution、backtest signal、session window、prospective-as-of、portfolio compare 與 readiness 的共通語意收斂到可測試 seam，並保留每個 strategy family 的 domain locality。

**Blocked by:** 01 — 固定 CLI／Evidence Contract Baseline；02 — 建立 Deterministic Artifact／Provenance Foundation；06 — 建立 Market Source Adapters

**Status:** completed

- [x] strategy lifecycle、signal-window、session mapping、prospective-as-of 與 readiness 的既有外部行為保留。
- [x] 至少兩個 strategy family 仍由同一 execution seam 驗證，domain rule 留在 strategy／backtest。
- [x] `tools/common/cli_execution.py` 統一固定 UTF-8、無 shell、JSON envelope parsing，降低 process coupling。
- [x] Strategy 26 項、Backtest 86 項、Portfolio 9 項與共同 CLI baseline 通過。
- [x] 未改變 strategy qualification、投資判斷或 Paper／Live 資格。
