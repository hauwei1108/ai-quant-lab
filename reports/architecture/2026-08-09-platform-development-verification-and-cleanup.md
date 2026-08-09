# 平台開發驗證分層與殘留檔清理報告

## 結論

平台開發已改為 `development → milestone_verification → operational_release`。Development只做受影響Module的目標測試與輕量Receipt；完整測試、Audit、Review與影響固定點集中到Milestone；任何Automation、Paper、Live、Risk、Broker、正式部署或實際排程變更仍須完整Operational Release Gate。

## 效能證據

- Development防退化目標測試、YAML解析與diff檢查：3.1至3.4秒。
- Milestone完整`go test -count=1 ./...`：74.16秒。
- `go vet ./...`：1.31秒。
- CLI Contract Baseline：2 tests，4.66秒。
- `report audit --cycle 2026-08-09`：35.18秒，2,752 checks、0 blocking failures、143個既有非阻塞legacy gaps。

因此，一般局部開發不再重複支付約115秒的完整Milestone成本；只有整合邊界才集中執行一次。

## Artifact分類與清理

- 初始未追蹤檔：1,087個、10,734,067 bytes。
- 主要來源是舊`workspace/automation`、`workspace/qa`、`workspace/release-preflight`及其他Runtime Evidence。依不可變Evidence政策保留，日常Development改用tracked diff與明確Module路徑，不展開這些歷史目錄。
- 已刪除22個可重建`__pycache__`目錄，共32個`.pyc`、2,896,360 bytes；不可復原但可由Python重新產生。
- Repository根目錄`.pytest_cache`因Windows ACL拒絕讀取、接管與刪除，無法驗證內容，依Unknown隔離原則保留；它被`.gitignore`排除，不進入日常Git變更清單。
- 未刪除Runtime Evidence、Memory Index、Control-plane Receipt、Risk Decision、通知Receipt、Preflight Trace或任何已追蹤檔。

## Review修正

集中Standards／Spec Review先發現：Development仍被總憲章Handoff規則卡住、Operational觸發漏列Risk／Broker／部署／排程、Receipt來源分類錯誤，以及Plan把待傳播工作誤記為未決事項。上述P1均已修正並加入防退化測試。

## 營運影響

本變更只有治理與開發流程效果；未修改Go交易Runtime行為，未變更Automation、Paper、Live、Risk、Broker、Context、Model或Cost Policy。`offline_milestone_verified`不得冒充`operational_ready`。
