# 06 — 建立 Market Source Adapters

**What to build:** 將 FinMind、TAIFEX 與 Shioaji 的 source acquisition 放入可替換 adapter seam，讓 market domain implementation 保留時間、session、商品與 normalized artifact 語意。

**Blocked by:** 01 — 固定 CLI／Evidence Contract Baseline；02 — 建立 Deterministic Artifact／Provenance Foundation

**Status:** completed

- [x] FinMind、TAIFEX 與 Shioaji source acquisition 已集中到可替換 adapter；normalized artifact 語意仍在 market domain。
- [x] source error、response schema 與 SDK lifecycle 可由 fake source 驗證，時間正規化仍由 domain layer 保持原契約。
- [x] Market CLI 28 項與共同 CLI baseline 通過，既有 provenance、Session coverage 與 error／exit behavior 保留。
- [x] 未改變市場 mandate、商品、策略規則或投資判斷。
- [x] 舊 urllib／SDK transport helper 已由薄 compatibility wrapper 取代，未保留第二份 transport implementation。
