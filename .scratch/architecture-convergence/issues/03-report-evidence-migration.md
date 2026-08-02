# 03 — 遷移 Report Evidence Lifecycle

**What to build:** 將 Report 的 runtime identity、operational preflight、governance bundle、release-scoped audit 與 readiness evidence 逐步遷移到 deterministic artifact／provenance foundation，讓使用者看到的 CLI 與 evidence 語意保持等價。

**Blocked by:** 01 — 固定 CLI／Evidence Contract Baseline；02 — 建立 Deterministic Artifact／Provenance Foundation

**Status:** completed

- [x] Report 的 byte snapshot、文件解析、不可變發布、artifact reference 與 CLI envelope 已接上共用 foundation。
- [x] runtime identity、preflight、governance bundle、release audit 與 readiness 保留既有 schema、error code、exit code 與 fail-closed 判定。
- [x] 既有 immutable evidence 不被覆寫；新 producer 仍透過既有 versioned binding 發布。
- [x] Report CLI 102 項、operational-cycle E2E 6 項與共同 CLI baseline 通過。
- [x] caller inventory 確認剩餘函式是 policy／error translation wrapper，不再持有第二份 byte-level publisher 或 parser。
