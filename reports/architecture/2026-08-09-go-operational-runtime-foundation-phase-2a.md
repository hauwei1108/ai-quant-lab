# Go Operational Runtime Foundation Phase 2a

## 結論

Phase 2a 已完成離線 Go Operational Runtime 基礎：pure-Go SQLite Store、Schedule Run 生命週期、可注入 Scheduler seam、Runtime Host 與未安裝的 Windows Service 候選入口。

目前狀態為 `offline_milestone_verified`。本批沒有安裝 Service、建立正式排程、切換營運 Caller，也沒有變更 Automation、Paper、Live、Risk 或 Broker。

## 實作結果

- 固定 `modernc.org/sqlite v1.56.0`，`CGO_ENABLED=0` 可測試與建置。
- 沿用既有兩個 SQL Migration，精確驗證檔名、版本與 SHA-256，Migration SQL 與紀錄同 transaction。
- 啟用 WAL、foreign keys 與 5000ms busy timeout。
- 支援既有 Cycle、Claim、Heartbeat、Terminal、Lease、retry、immutable event chain 與 transactional outbox 語意。
- Terminal 支援 late 落庫後 fail closed、artifact SHA 冪等及衝突拒絕。
- Event／Outbox 使用完整資料列 snapshot、Asia／Taipei microsecond timestamp 與 Python-compatible canonical hash；Python `ops db verify` 可驗證 Go 事件鏈。
- Scheduler 透過 LifecycleStore、Clock、Executor seam 可替換；日盤、夜盤、跨午夜都有離線覆蓋。
- Runtime Host 只提供 start／stop／health；候選執行檔不安裝、不註冊、不設定正式排程。

## 雙軸審查

- Standards Review（Luna `019fe5b2-18cd-7571-8281-b342ca230835`）：原發現 Migration／Recovery 封裝、Store Close 競態、Release eligibility、完整 snapshot 與 Scheduler concrete dependency；blocking 項已修正。測試 setup 的 Data Clumps 為非阻塞維護建議。
- Spec Review（Luna `019fe5b2-19ac-7460-9c25-b4acc17e9acd`）：原發現 timestamp、Event／Outbox、Terminal artifact、Release 自建與長 Cycle ID parity；blocking 項已修正。每次 Scheduler Run 不強迫三個 Session 同時出現，因不同 Session 由不同時間觸發；三者仍有獨立離線 coverage。

## 驗證

- 目標 Go tests：通過。
- `CGO_ENABLED=0 go test -count=1 ./...`：通過。
- `CGO_ENABLED=0 go vet ./...`：通過。
- `CGO_ENABLED=0 go build ./cmd/quant-runtime-service`：通過。
- Python Oracle 驗證 Go 事件鏈：通過。
- Go race detector：未執行；Windows 主機缺少 `gcc`，而正式 Runtime 契約禁止 CGO。此限制不冒充已通過結果。
- Repository Audit：2,752 checks、0 failures、143 個既有非阻塞 legacy gaps；Artifact SHA-256 `d3884325510cc229598d624c6ff020532164f313ba4c5be714dc05c334f8d253`。

## 邊界

此里程碑只完成離線 Runtime Foundation。正式 Scheduler、Windows Service 安裝、Automation／Paper Caller 切換及任何 Risk／Broker／Live 接入都必須另立 `operational_release`，通過 Operational Preflight 與獨立 Operational QA。
