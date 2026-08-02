# 02 — 建立 Deterministic Artifact／Provenance Foundation

**What to build:** 建立一個具足夠 depth 的 deterministic artifact／provenance module，集中 byte snapshot、normalization、SHA-256 binding、immutable publish 與 provenance verification 的共通語意，並在既有 CLI contract 下可被驗證。

**Blocked by:** 01 — 固定 CLI／Evidence Contract Baseline

**Status:** completed

- [x] 以既有 baseline 定義 deterministic artifact 與 provenance 的不變行為。
- [x] 以 expand 方式接入新 implementation，舊 caller 在遷移前仍可工作。
- [x] 透過公開 CLI 與 evidence verifier 驗證 byte、hash、path、schema 與 immutable semantics。
- [x] 保留 fail-closed、supersession／correction 與 zero-authority 語意。
- [x] 證明新 module 不成為 Registry、Risk、Broker、Automation 或 Live 的替代 authority。
