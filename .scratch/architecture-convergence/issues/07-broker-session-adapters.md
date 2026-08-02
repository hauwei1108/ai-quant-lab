# 07 — 建立 Broker Session Adapters

**What to build:** 將 production-read-only 與 simulation session 分別收斂到受治理的 session adapter seam，讓 broker command 保持模式隔離、秘密邊界與唯一券商出口。

**Blocked by:** 01 — 固定 CLI／Evidence Contract Baseline；02 — 建立 Deterministic Artifact／Provenance Foundation

**Status:** completed

- [x] production-read-only 與 simulation session 具獨立 lifecycle；simulation 強制 `simulation=True`，production 強制 `simulation=False`。
- [x] Broker 唯一出口、Risk rejection 不可覆寫與不得送出實盤委託的既有規則未改變。
- [x] Broker CLI 50 項測試通過，涵蓋 login／logout、錯誤分類、秘密邊界與 simulation hardening。
- [x] 未建立或讀取 Repository `.env`，秘密未寫入新 logs、evidence 或 tests。
- [x] simulation adapter 沒有 production write parameter，治理 context 仍由 broker CLI 先驗證。
