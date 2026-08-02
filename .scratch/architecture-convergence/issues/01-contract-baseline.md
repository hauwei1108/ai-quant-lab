# 01 — 固定 CLI／Evidence Contract Baseline

**What to build:** 建立所有主要 CLI 的可重複 contract baseline，讓既有 command invocation、JSON envelope、exit/error behavior、immutable evidence 與 required Session 語意都有獨立且可回歸的行為證據。

**Blocked by:** None — can start immediately

**Status:** completed

- [x] 為 report、ops、market、broker、strategy、backtest 的公開 CLI 行為建立 characterization tests。
- [x] 以獨立 known-good literals 或 frozen evidence 建立 golden expectations，不從 implementation 重新計算預期值。
- [x] 固定成功、拒絕、unknown、fail-closed、invalid binding 與 immutable artifact 行為。
- [x] 建立 day、night、cross_midnight 的 contract coverage matrix，並標明目前 task context 不得縮小 operating scope。
- [x] 證明 baseline 不改變任何 CLI、evidence、Risk、Broker、Paper、Live 或 Automation 權限。
