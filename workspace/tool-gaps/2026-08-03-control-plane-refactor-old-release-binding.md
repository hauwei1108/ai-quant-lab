# Control Plane Refactor 既有 Release Binding Tool Gap

- 發現日期：2026-08-03
- 影響 Release：`tmf-paper-rc-20260803-22`
- 發現命令：`python tools/ops/bin/ops.py release verify --release-id tmf-paper-rc-20260803-22`
- 精確結果：`release_semantic_cross_binding_invalid`；`release_binding_sha256:tool.ops` 與目前 `tools/ops/bin/ops.py` SHA 不一致。
- 根因：本次重構把 Ops 的 Automation config snapshot／runtime identity adapter 接到 `tools/common/automation_control_plane.py`，因此 `tool.ops` producer bytes 已改變；Frozen Release 的 immutable binding 不可回填。
- 安全狀態：未修改 `tools/REGISTRY.yaml`、未恢復任何 Automation、未執行 Runtime、Canary、Paper、Live、Risk、Broker 或交易；`ops health`、`ops db verify` 仍通過。
- 影響：RC22 不再是本次 code revision 的有效 Frozen Release；不得把舊 Release verify 失敗改寫成通過，也不得用舊 Release 宣稱本次重構已具 operational_ready。完成本重構後若要進入 Automation／Paper，必須另建新的 Release、事前 QA Plan、獨立 Operational QA 與 required Session gate。
- 處置：保留 RC22 immutable evidence；以新 producer SHA 建立新 release-scoped evidence，並在 Operational QA 未通過前維持 failed closed。
