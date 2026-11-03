# rules/ 資料索引

`rules/` 是 Runtime 與 CLI 讀取的政策資料，整個目錄會複製進 Runtime 映像。各檔的狀態以檔內 `status` 與讀取它的程式為準，本索引只負責導覽。開發 Agent 的工作規則放在 `CLAUDE.md` 與 `.claude/`，不放在這裡。

維護規則：

- 綁定 SHA 的檔案不得原地修改；要改就建立新版本檔，隨新的 Paper Release 生效。
- Risk 與 Broker 檔案不得靠推測刪除，條件以 `.claude/rules/trading-safety-code.md`「刪除與政策檔」為準。

## Paper 進場與名單

- `experimental-paper-entry.md`：唯一可阻止上 Paper 的五條安全線與最小進場檢查（綁定 SHA）。
- `experimental-paper-fast-path.md`：固定策略、有界 Paper 策略名單與既有範圍內有界修復的最短流程（綁定 SHA）。
- `tmf-multi-day-paper-1.5.0.yaml`：TMF 多日 Portfolio 政策（綁定 SHA；上限跟著策略數放大，本版日盤 2、multi-day 3、帳戶 5 口，總計畫損失 20,000、權益 11.25%，multi-day lane 每口跨夜壓力上限 20,000）。
- `provisional-paper-admission-1.1.0.yaml`：暫定 Paper 候選的准入條件（日盤 lane 與 multi-day lane 的曝險宣告），由 `ops provisional-paper assess` 使用。

## Risk 與 Broker

- `risk-policy.yaml`：Context 沒有引用 Risk Policy 時的保守 fallback。
- `risk-policy-1.3.0.yaml`：Experimental Paper Context 使用的 Risk Policy（Release 綁定）。
- 舊版 `risk-policy-1.1.0.yaml`、`risk-policy-1.2.0.yaml` 已搬到 `tools/risk/tests/fixtures/`，僅供 `tools/risk/tests` 使用，不再屬於 Runtime 的 `rules/`。
- `paper-broker-policy-tmf-1.2.0.yaml`：TMF Paper Broker 政策（Release 綁定），也是 Context 沒有引用時 `broker.py` 的 TMF 預設。
- `paper-broker-policy-tmf-1.1.0.yaml`：已被 1.2.0 取代；1.2.0 的 `supersedes` 以 SHA 引用它，沒有程式讀取。
- `paper-broker-policy-tmf-1.0.0.yaml`：已被取代，沒有程式讀取；1.1.0 的 `supersedes` 以路徑引用它。刪除依 `.claude/rules/trading-safety-code.md`「刪除與政策檔」另案處理。
- `paper-broker-policy.yaml`：`broker.py` 的 TX 預設。

## 選擇器與政策

- `active-validation-policy.yaml` → `validation-policy-2.1.0.yaml`：新策略的 Validation Policy。`backtest validate` 接受 2.0.0 與 2.1.0；2.1.0 只改 Experimental Paper 的前瞻計數語意，歷史 Validation 的門檻效果與 2.0.0 相同，CLI 會核對政策檔的 `historical_validation` 效果並把檔案 SHA-256 寫進 Validation 結果，不符就拒絕。
- `active-market-source-reconciliation-policy.yaml` → `market-source-reconciliation-policy-1.0.0.yaml`：行情來源對帳政策。

## 市場與商品

- `calendars/taifex-<年>.json`：交易日曆，目前只有 2026；缺少下一年的檔案時，依日曆的 Paper 路徑會 fail closed。
- `market-regime/`：`tmf-daily-1.0.0.yaml`、`tmf-daily-3.0.0.yaml`、`tx-daily-1.0.0.yaml`，由 Strategy Version 與 Runtime 綁定。
- `product-specs/`：`tmf-1.0.0.json`、`tx-1.0.0.json` 商品規格。
- `execution-profiles/`：`tmf-night-direct-1.1.0.yaml`，經 Readiness Plan 以路徑加 SHA 載入。

## 治理文字

- `decision-change-control.md`：Owner 決定的項目、Agent 自主範圍與重大 Decision 的影響檢查。
- `security.md`：Runtime 秘密注入、開發用憑證與禁止事項。
- `strategy-lifecycle.md`：策略生命週期。
- `research-sample-recency.md`：研究樣本的新舊分工與升級邊界。
