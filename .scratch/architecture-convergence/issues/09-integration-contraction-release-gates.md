# 09 — 整合驗證、刪除舊路徑與治理 Release Gate

**What to build:** 整合所有 migration slices，確認外部 contract 與治理語意等價，刪除所有剩餘舊 implementation，並完成 code review、版本控制同步與必要的 operational release gate。

**Blocked by:** 05 — 完成 Report／Ops 遷移並刪除重複 Implementation；06 — 建立 Market Source Adapters；07 — 建立 Broker Session Adapters；08 — 收斂 Strategy／Backtest Execution Seam

**Status:** ready-for-agent

- [ ] 完成全 repository caller／duplicate inventory，證明舊 implementation 已無使用者。
- [ ] 執行相關 CLI tests、E2E、YAML／JSON validation、secret scan、`report audit` 與 decision-impact final rescan。
- [ ] 覆蓋 day、night、cross_midnight required Session；不得以 intraday Context 代替缺少的跨 Session evidence。
- [ ] 若變更可能進入 Automation、Paper 或 Live，先完成 operational preflight 與獨立 Operational QA；不得以離線測試冒充 operational_ready。
- [ ] 執行 Standards／Spec code review，確認 staged diff 只含本架構收斂範圍。
- [ ] 建立清楚 commit、push 當前分支並驗證 local HEAD、tracking branch 與 `git ls-remote` 一致。
