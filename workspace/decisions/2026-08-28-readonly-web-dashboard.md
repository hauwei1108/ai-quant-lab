---
decision_schema_version: 1
decision_id: readonly-web-dashboard-20260828
created_at: 2026-08-28T15:26:47+08:00
owner: AI Hedge Fund Manager
status: approved_in_implementation
impact_scan_status: completed
unresolved_items: 1
decision_type: same_codebase_separate_readonly_paper_live_dashboard
decision_source: 使用者完成 Dashboard Grill，確認手機／電腦瀏覽器、Paper／Live 分頁隔離、Google owner-only 登入、只讀資料、每分鐘更新、重大問題 Email，以及 AWS 獨立服務部署方式
refines:
  - workspace/decisions/2026-08-27-paper-live-separated-runtime-services.md
authority_effect: none
investment_decision: false
risk_approval: false
execution_authorization: false
paper_expansion_permitted: false
live_effect: none
unresolved:
  - google_oauth_client_and_owner_allowlist
---

# Read-only Web Dashboard

## Human Decision

1. Paper 與 Live Dashboard 使用同一份 codebase，但各自執行獨立的固定-mode Web Service 與網頁；Paper 只讀 Paper SQLite，Live 只讀 Live SQLite，不提供環境切換。
2. Paper Dashboard 使用 AWS EC2 本機 `127.0.0.1:8088`，由現有 Cloudflare Tunnel 的 `https://paper.aiquantstack.com` 提供外部 HTTPS 入口；不開 EC2 inbound port，不修改 Security Group。
3. Dashboard 只提供 GET read-only data routes，不提供 Buy、Sell、Flatten、策略切換、Risk 修改、Live 啟用、EOD 或 Reconciliation 控制。
4. 登入使用 Google OAuth，僅允許一個已驗證的 Owner 帳號。Client secret、Owner allowlist 與其他 OAuth 設定只能由部署 Secret Store／正式設定注入，不得進 Repository、命令列、Log 或 SQLite。
5. 首頁優先顯示今日狀態、目前部位、今日損益與系統摘要；其後顯示 Decision、標準交易 Stage Timeline、Performance 與 Recent Trades。Paper 必須有明顯 Simulation 標示。
6. UI 每分鐘自動更新並提供手動 Refresh；可用日期選擇器查詢歷史。重大 Runtime、Broker、EOD、Reconciliation 問題沿用既有 Email／Alert／CloudWatch，不在 Dashboard 建立第二套告警邏輯。
7. 沒有可靠 Evidence 的欄位顯示 `UNKNOWN`／`Unavailable`／`—`；不得把沒有資料猜成 0、Cash 或 Flat。Live 即使有 Dashboard，也必須維持 stopped、zero-authority，且不得 fallback 讀 Paper。

## Bounded Impact Check

- Paper／Live／Risk／Broker／Execution：只增加觀察介面；不改策略、風控、委託、券商、停損、歸零、對帳或 Live authority。
- Network：只使用既有 Cloudflare Tunnel origin；不開 EC2 inbound、不修改 Security Group。
- Data：每個 service 的 Reader 在建立時固定 mode 與 SQLite path，使用 read-only 連線；不建立交易資料副本。
- Deployment：Dashboard service 的安裝與啟動必須 fail closed on missing OAuth config；不得因 Dashboard 失敗停止或改變 Paper Runtime。
- Current gap：目前只有 binary、Read Model、HTTP Handler 與 UI source；Google OAuth credentials、systemd service、Cloudflare origin 啟動驗證仍待完成。

## Completion Contract

- `curl http://127.0.0.1:8088/healthz` 回傳 Paper、read-only health。
- `systemctl status aiql-dashboard` 顯示 active；service 使用 Paper Runtime SQLite 與 Operation Log SQLite 正式路徑。
- Cloudflare public hostname 仍指向 `http://127.0.0.1:8088`，無 inbound rule 變更。
- Google OAuth 僅允許 Owner；未設定或驗證失敗時 Dashboard 不提供資料頁。
- Live service／container 保持 stopped，且 Paper／Live 資料來源互不 fallback。
