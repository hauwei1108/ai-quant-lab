---
decision_schema_version: 1
decision_id: aws-host-native-shioaji-broker-20260811
created_at: 2026-08-11T14:00:00+08:00
owner: AI Hedge Fund Manager
status: approved_in_implementation
impact_scan_status: completed
unresolved_items: 0
decision_type: broker_runtime_location_and_deployment_contract
decision_source: 使用者在本 Thread 接受「Go Runtime 保持 Image、Shioaji Tool 改在同一台 EC2 的 Host Linux 執行」
authority_effect: execution_location_only
investment_decision: false
risk_approval: false
execution_authorization: false
paper_expansion_permitted: false
live_effect: none
---

# AWS Host-native Shioaji Broker Gateway

## Human Decision

由於同一組 Shioaji 憑證在 Windows 與 WSL 原生程序可成功登入，但在本機與 AWS 的多種 Docker 組合皆於連線階段失敗，使用者批准以下混合部署：

1. Go Runtime、Repository Tool 原始碼與發行版本仍使用 Linux ARM64 OCI Image。
2. 只有需要 Shioaji 網路連線的 Broker／Market 唯讀命令，改由同一台 EC2 的 Host Linux Python 執行。
3. Runtime Container 只透過本機 Unix Socket 呼叫受限的 Broker Gateway；不開 TCP port、不新增 Security Group inbound，也不新增 EC2、Kubernetes 或其他常駐運算資源。
4. Host Gateway、Python wheelhouse、Tool 原始碼與 Container 必須來自同一個 exact Image digest；部署及回滾必須一起切換。
5. Shioaji Secrets 只注入 Host Gateway 的記憶體暫存區，不再掛載進 Operational Container；Development 不取得 Secrets，也不掛載 Broker Socket。
6. 初始 Gateway 只接受固定的 Broker／Market 唯讀命令。不得開放任意 Shell、CA 啟用、交易訂閱、下單、取消或改單。

## Interface

- Runtime 送出固定 JSON：`schema_version`、`tool` 與 `arguments`。
- Gateway 只回傳既有 Tool 的 stdout、stderr 與 exit code，不改變 Broker／Market CLI envelope。
- Unix Socket 是同機私有介面；只有 Operational Container 的非 Root UID／GID 可連線。
- Gateway 將 Container 路徑限制並轉換到 Operational EBS 或該 exact digest 的唯讀 Release；不得讀取任意 Host 路徑。

## Bounded Impact Scan

- 權限、資金與 Live：不新增投資、Risk、Broker、Paper 或 Live 權限；`transaction_authority=false`、`live_effect=none` 維持不變。
- Broker 與 Execution：Broker Tool 仍是唯一券商出口。Gateway 白名單不含 Execution、下單、取消、改單、CA 或交易訂閱。
- Market：只有 `quote`、`contracts`、`session-evidence` 等 Shioaji 唯讀命令走 Host；既有 FinMind 與本地資料命令維持 Container 內執行。
- Secret：Shioaji Secrets 從 Container mount 移至 Host tmpfs，Image、EBS、Docker inspect、Repository 與日誌皆不保存秘密值。
- Deployment／Rollback：Host Gateway 從 exact digest 解出並建立 Host Python venv；Operational 部署、Watchdog 重建與 rollback 均以同一 digest 同步處理。
- Development／GitHub：GitHub OIDC 仍只能自動部署 Development；Development 沒有 Socket 與 Shioaji Secrets，不能繞過隔離。
- 成本：沿用同一台 `t4g.small` 與既有 EBS／ECR／CloudWatch，不新增固定 AWS 服務費；只有 Image 大小與部署時間小幅增加。
- Recovery：Watchdog 同時檢查 Container 與 Host Gateway。Recovery Gate 存在時仍禁止自動重啟 Operational；未知委託狀態仍須先 Status／Reconcile。
- First migration：舊 Operational digest 沒有 Host payload，不能冒充 Hybrid rollback。第一次 Hybrid 成功前以 migration marker 保持既有 Container 運作；第一次成功後若尚無第二個相容 Hybrid digest，故障時 fail closed／不交易，不把 Secrets 降回舊 Container 路徑。

## Release Boundary

本決策只批准執行位置與部署契約。正式切換前必須通過 ARM64 Image 建置、wheel 安裝、Unix Socket 隔離、Secret 不外洩、真實 Shioaji 唯讀登入與合約查詢、Container／Gateway 重啟、exact-digest rollback、CloudWatch 與獨立 Operational QA。此決策不解鎖 Paper 或 Live。
