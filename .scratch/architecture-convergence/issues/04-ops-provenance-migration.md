# 04 — 遷移 Ops Runtime／QA Provenance

**What to build:** 讓 Ops 的 formal runtime identity、QA Plan／Decision、semantic cross-binding、runtime smoke 與 release provenance 使用與 Report 一致的 provenance seam，消除固定 producer path 與重複驗證語意造成的漂移。

**Blocked by:** 01 — 固定 CLI／Evidence Contract Baseline；02 — 建立 Deterministic Artifact／Provenance Foundation；03 — 遷移 Report Evidence Lifecycle

**Status:** completed

- [x] QA Plan、runtime receipt、Registry binding、producer path／SHA 與 release／cycle binding 仍由共用 reference／snapshot seam 驗證。
- [x] invalid、unknown、failed-closed 與 runtime_verified 語意保留，沒有把觀察證據升級成執行或交易權限。
- [x] Ops CLI 70 項、Report CLI 102 項、operational-cycle E2E 6 項與共同 CLI baseline 通過。
- [x] required Session、零交易 Operational QA 與正式 Automation 身分限制未放寬。
- [x] 剩餘 Ops 函式僅保留 policy-specific validation 與 error translation，byte mechanics 已移除重複實作。
