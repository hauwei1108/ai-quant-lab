# 05 — 完成 Report／Ops 遷移並刪除重複 Implementation

**What to build:** 完成 Report 與 Ops 全部 evidence／provenance caller 遷移，通過外部 contract 與治理回歸後，刪除不再被使用的重複 validator、serializer 與 producer binding implementation。

**Blocked by:** 03 — 遷移 Report Evidence Lifecycle；04 — 遷移 Ops Runtime／QA Provenance

**Status:** completed

- [x] repository search 確認 Report／Ops 的低階 parser、publisher、reference digest 與 envelope caller 已統一進共用 seam。
- [x] 舊低階 implementation 已刪除；保留的函式是薄 policy／error translation wrapper，沒有旁路 authority。
- [x] Report／Ops CLI、evidence、operational-cycle E2E 與 fail-closed regression 通過。
- [x] 未執行任何歷史 immutable evidence、RC artifact、Registry authority 或既有 SHA-256 binding 的覆寫。
- [x] migration inventory 已以本 ticket、spec 與 baseline report 留存，供 release gate 使用。
