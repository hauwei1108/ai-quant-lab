# 前瞻 Shadow 觀察

## 現況

目前沒有排程執行 Shadow 每週批次，Repository 裡也沒有觀察狀態目錄；前瞻證據目前主要來自 provisional 與 Experimental Paper。只有 Owner 或已核准的研究計畫明確開啟某個策略的 Shadow 觀察時才使用本檔。開啟時，在該觀察的版本化 Protocol 中指定狀態與 Run 的存放位置，不得放在 `tests/repositoryhygiene/` 禁止追蹤的產生物目錄。

## 定位

在不送單、不模擬成交、不改變策略生命週期的前提下，累積策略凍結日之後的獨立前瞻證據。Shadow 是長期研究觀察，不是 Paper，也不是正式 Validation；它不阻擋已批准的 Experimental Paper，也不是第一次 Live 前必須等待的項目。既有 Validation 結果不可覆寫；之後若達到重驗門檻，仍須建立新的 Validation Plan 與 Validation ID。

## 權限

- 資料只經 Market CLI 檢查與同步。
- 只用 Backtest CLI 與事前固定的 Config。
- 新的 Validation Cycle 只在達到重驗門檻且 Owner 批准後建立。
- 不涉及 Portfolio、Execution、Risk Tool 或 Broker Tool。

## 頻率

- 預設台北時間每週五盤後批次。每次處理自上次成功觀察後所有尚未納入的完整交易日，不只取排程當日。
- 排程頻率只決定何時計算，不改變 `prospective_start`、資料連續性或完成日數的計算。
- 週末、休市或沒有新的完整交易日是正常等待：不算失敗，也不建立空回測。

## 狀態鏈

- 既有 Observation 基準不得覆寫。最新狀態由不可變的 State 鏈表示：每個 State 有唯一 `state_id`、`immutable: true`，以及前一個 State（首版則為基準檔）的路徑與 SHA-256。
- 讀取時依 `supersedes` 鏈與時間戳選出可驗證的最新 State，不得只憑檔名排序而忽略鏈結。
- 每次成功、正常等待或失敗後若需要更新狀態，一律新增 State，不修改已被引用的舊檔或既有不可變 Run。

## Engine Fingerprint

1. 執行前呼叫 `backtest fingerprint --engine <engine_id>`，結果必須與 Protocol 凍結值完全一致；不一致即停止該策略。
2. 整個 `backtest.py` 或整個測試檔的雜湊只作 Evidence，不能取代 Engine Fingerprint。
3. Fingerprint 登錄的任一實作元件或 Golden Test 缺失時 fail closed。
4. Engine Fingerprint 改變時，先用 `prospective_start` 以前的固定資料做相容性重現。結果完全一致，可由新 Protocol 保留原起點；不一致，交給 `strategy-validator` 判定重設起點、終止觀察或建立新策略版本。
5. 不得用 `prospective_start` 之後的績效放寬門檻或宣告 Runtime 相容。

## 每週批次

1. 讀基準、最新且鏈結可驗證的 State 與版本化 Protocol；驗證 Strategy、Config、Protocol 與 Engine Fingerprint 的 SHA-256。
2. 以 `market data status --product TX` 確認最新不可變資料分區；必要時只經 Market CLI 同步。
3. 有尚未處理的完整交易日時，才以 State 指定的固定 Config 執行 `backtest run`。
4. 不改參數、不縮短失敗期間、不刪虧損交易、不改 Regime 規則。
5. 記錄所有新完整交易日的資料截止點、Run ID、完整往返、主要績效與 Regime 曝險，再新增 State 保存資料截止日、最新成功 Run 與累積狀態。
6. 成本只依實際 Provider 用量或明確異常記錄（[funnel.md](funnel.md)「成本紀錄」）。

## 失敗

- 以下情況停止後必須留下可稽核紀錄（停止點、已完成檢查、原因、影響範圍與處置），不能只寫成本紀錄：Runtime、Strategy、Config、Protocol 或 Context 雜湊不符；Golden Test 失敗或 Fingerprint 元件缺失；CLI 非預期錯誤或缺少必要能力；資料完整性、Regime 禁令或持倉契約完整性失敗。
- 普通的策略淘汰只記在 Observation 或 Run。只有資料污染、Runtime 損壞、權限錯誤、重大跨角色阻塞或可能影響既有交易安全時才建立 Incident；CLI 確實缺少契約能力時才在 `workspace/tool-gaps/` 記錄 Tool Gap。

## 重驗門檻

同時符合版本化 Protocol 的下列條件時，只能提出「建立新 Validation Cycle」的待批准事項：

- 自 `prospective_start` 起至少 252 個完整交易日；
- 至少 10 次完整往返；
- Strategy Library 與固定 Config 的雜湊沒有改變；
- 沒有禁止或 `uncertain` Regime 曝險。

達到門檻不代表策略通過，也不會自動進入 Paper 或 Live。原本的 `needs_revision`、失敗 Gate 與歷史限制永久保留；日數達標但交易不足時繼續觀察，不得為提高活動量而改規則。

## 決策效果

```yaml
automatic_validation: forbidden
automatic_paper_promotion: forbidden
automatic_live_promotion: forbidden
portfolio_decision: false
risk_or_broker_use: forbidden
changes_current_experimental_paper: false
```
