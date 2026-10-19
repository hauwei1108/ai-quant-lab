# 平台開發驗證階段

平台開發分成 `development`、`milestone_verification`、`operational_release` 三個階段。安全閘門不取消，但不把營運發布等級的驗證套到每個局部步驟。開工時宣告唯一一個階段。

## 選擇階段

1. `development`：在已批准的 Scope、Decision、語言、Runtime 與外部 Contract 內，做可回復的局部變更。
2. `milestone_verification`：一組可整合的能力完成，準備宣稱離線里程碑、切換共享 Caller、修改共同 Seam／Contract，或結束一個開發批次。
3. `operational_release`：符合完整 Operational Release 觸發條件的變更。觸發與排除條件只在 `paper-ops` 的 operational-release reference「何時適用」維護，本文件不另列清單。

- Experimental Paper 進場（首次單日、固定單一策略日常、有界 Paper 策略名單）與既有範圍內的有界修復，先依 `rules/experimental-paper-entry.md`、`rules/experimental-paper-fast-path.md` 分流；分流方式與各情況的獨立檢查以 `paper-ops` skill 為準。符合者不套用完整平台驗收；涉及安全路徑仍需目標回歸、獨立檢視與同 Runtime 演練。
- 是否真的需要完整 Operational Release（觸發條件、排除條件、最低發布要求、證據分級）以 `paper-ops` 的 operational-release reference 為準；有界修復先依上一條分流。
- 無法判定時不得自行降級；涉及交易權限或交易營運狀態一律用 `operational_release`。

## development

最低要求：

- 確認變更仍在已批准的 Decision、Scope、方案與既有 Contract 內。
- 只讀本次 Module、直接依賴與相關測試；不為了「完整」預設載入歷史 Evidence。
- 跑受影響 Package 的編譯、單元或契約測試，以及格式檢查與 `git diff --check`。
- 測試失敗、Contract 漂移、共享 Seam 需要改變或範圍不明時，立即停止並升級階段。
- 局部實作細節可在主 Session 直接完成；用 implementer 時只需簡短回報，主 Session 重讀變更並跑目標測試即可收件。

不需要：逐項 Handoff、Parent Report、全域掃描、完整 `go test ./...`、`go vet ./...`、`report audit`（留到 milestone_verification）、獨立審查、Operational Preflight 或 Operational QA。

回報先說 Owner 主目標的實際狀態與剩餘必要工作，再列 `changed_paths`、`targeted_tests`、`blockers`、`next_step`。局部修改成功不能寫成整個任務完成。這份回報不是營運 Evidence，也不取得放行權。

特例：

- Dashboard UI 與唯讀 API 用 `node scripts/dashboard.mjs check` 驗證；發布只檢查該版本、服務終態與 Paper 隔離，不因需要上傳映像就變成交易 Runtime 的完整 Operational Release。
- Host control 只跑程式包與受影響的控制測試。
- 固定交易規則、Risk／Broker 或交易狀態的變更，仍走原本的分流。

## milestone_verification

集中執行一次：

- 全部相關 Go 測試與 `go vet`。
- 外部 CLI／Evidence Contract 一致性，以及必要的真實唯讀 probe。
- YAML／JSON、SHA-256、秘密掃描、格式、Migration 與回滾檢查，以及 `go test ./tests/repositoryhygiene/...`。
- Repository Audit：`report audit --cycle <date>`；有 Release 時加 `--release-id` 與 `--scope-manifest` 做 Release-scoped Audit（`tools/report/CLI.md`）。`go test ./tests/repositoryhygiene/...` 不取代它。
- 由沒有直接實作的人或 Agent 檢查重要 Contract 與安全假設：安全路徑用 `safety-reviewer`（範圍依 plan-change 的「獨立檢查」）。Standards／Spec 審查由 Owner 執行 `/standards-spec-review`（模型不會自動載入它）；沒有執行就照實回報，不寫成已審查。
- 主 Session 重讀全部實際變更並彙總驗證，然後在里程碑邊界統一 commit、push 並確認遠端 SHA（plan-change 的「版本控制」）。

通過後才可宣稱 `offline_milestone_verified`。它不代表 Scheduler、Paper、Live 或投資效果已經驗證。

## operational_release

- 先完成上面的 Paper 分流判定。符合有界修復或 Experimental Paper 入口的，照該分流做，不宣稱 `operational_ready`。
- 其餘依 `paper-ops` 的完整 Operational Release 程序：除 milestone_verification 外，還要正式控制面的 Runtime 驗證、該 Release 實際 Exposure 的 E2E，以及 plan-change「獨立檢查」要求的檢查（`safety-reviewer`；Live 相關與 Go Paper 首次接手另需寫程式這個 session 以外的審查）。
- 任何較低階段的結果都不得冒充 `operational_ready` 或 Live 批准。Live 一律由 Owner 本人批准。

## 升級條件

development 出現下列任一情況，必須升級到 milestone_verification 或 operational_release：

- 外部 Contract 或共享 Seam 改變。
- 資料 Migration 或 Caller 切換。
- 權限增加或營運狀態變更。
- 影響排程、Paper、Live、Risk、Broker 或部署。
- Owner 要求正式完成或可上線的結論。
