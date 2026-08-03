# 10 — 收斂 Automation Control Plane Source Seam

**What to build:** 將 `report`、`ops` 與離線 Release evidence 目前各自判斷的 Automation Definition、TOML、Registry、status 與 SHA-256 binding，收斂到單一可測試的 control-plane identity module；明確區分 main Registry（現行營運真實來源）與 release Registry snapshot（候選 Release 證據來源），禁止隱式 fallback 或跨來源拼接。

**Blocked by:** 既有 architecture convergence decision 與 CLI／evidence contract baseline。

**Status:** blocked-after-implementation

- [x] 以 deterministic snapshot、Registry lookup、hash variant 與 source isolation 測試固定 seam。
- [x] 將 Report config inspection 接到明確的 control-plane source reference，保留既有 JSON、exit code、fail-closed 語意。
- [x] 將 Ops prompt binding 的 TOML 讀取接到同一 snapshot implementation，消除二次讀取與重複 hash 語意。
- [x] 以 RC23 candidate Registry snapshot 重播，證明候選 evidence 不會被 main Registry 的歷史漂移偷偷替代；正式 Runtime 仍只讀 main Registry 且不啟用。
- [x] 完成相關 tests、YAML／JSON validation、secret scan、Audit、decision-impact final rescan；Audit 保留既有 integrity 與 Frozen Release binding blockers，不宣稱 operational_ready。

**Non-goals:** 不修改 Tools Registry、Automation status、Paper／Live authority、Risk／Broker、required Session 或歷史 immutable evidence。
