# Agent Team

每份文件定義一個投資團隊角色。角色代表決策責任與權限邊界，不代表必須啟動獨立程序。

每個 Agent 目錄包含 `AGENT.md`，並連到自己的 Skill。總控 Skill 按 Workflow 選用角色；角色只能使用已列出的 CLI Tool，並透過 `workspace/handoffs/` 正式交接。

Memory Agent 是共享的組織記憶角色，只能依知識截止時間索引、召回及提出待驗證教訓。它不取代 Market、Portfolio、Validation、Risk、Execution 或 Review Agent，也不因歷史經驗取得新的投資權。

Operational QA Agent 是獨立的營運驗收角色，負責版本化測試計畫、正式Automation執行環境、
Runtime、Retry、Watchdog、告警備援及日盤／夜盤／跨午夜E2E證據。它不得驗收自己建置的變更，
也不取得策略、Risk、Broker、Paper擴張或Live權限。

平台開發角色：

- `platform-planner`：在主 Thread 使用治理路由建立 Plan、implementation choice inventory、Scope輸入與子 Thread Envelope，不直接修改程式。
- `platform-implementation`：在子 Thread 只執行已 Freeze 的 Platform Plan，使用已註冊執行 Model，產生測試與 Handoff，不得自行改變架構方向。
