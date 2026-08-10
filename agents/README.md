# Agent Team

每份文件定義一個投資團隊角色。角色代表決策責任與權限邊界，不代表必須啟動獨立程序。

每個Agent目錄包含`AGENT.md`並連到自己的Skill。總控Skill按Workflow選用角色；角色只能使用已列出的CLI Tool。正常交接使用簡短訊息或既有domain artifact，只有重大風險、Incident或正式Release才建立`workspace/handoffs/`紀錄。

Memory Agent 是共享的組織記憶角色，只能依知識截止時間索引、召回及提出待驗證教訓。它不取代 Market、Portfolio、Validation、Risk、Execution 或 Review Agent，也不因歷史經驗取得新的投資權。

Operational QA Agent是獨立的營運驗收角色，負責版本化測試計畫、正式Automation執行環境、
Runtime、Retry、Watchdog、告警備援及Release實際Exposure Scope的E2E證據。它不得驗收自己建置的交易Runtime變更，
也不取得策略、Risk、Broker、Paper擴張或Live權限。

平台開發角色：

- `platform-planner`：只為新架構、重大里程碑、Runtime／部署切換或不可逆Migration整理選項、Scope與驗收條件。
- `platform-implementation`：在已批准Scope與外部Contract內完成Module、測試與簡短回報；父Agent驗證實際diff。

歷史相容角色：`governance-release-manager`仍被既有Frozen Release以路徑與SHA-256綁定，因此原檔唯讀保留；它不是新工作的活動入口。已無活動caller且未被Release以檔案路徑綁定的QA Issue專用角色不再保留。
