# 前瞻 Shadow Observation Workflow

## 目的與定位

在不送單、不模擬成交、不變更策略生命週期的前提下，累積策略凍結日之後的獨立前瞻證據。

Shadow Observation 是長期研究觀察，不是 Paper Trading，也不是正式 Validation。它不阻擋目前已批准的 Experimental Paper 作業，亦不是第一次 Live 前的必要等待項目。既有 Validation 結果不可覆寫；未來若證據達到重驗門檻，仍須建立新的 Validation Plan 與 Validation ID。

## 權限

- Market Agent：只以 Market CLI 檢查及同步資料。
- Backtest Agent：只以 Backtest CLI 使用事前固定 Config 執行前瞻觀察。
- Validation Agent：只在達到重驗門檻且人類批准後建立全新 Validation Cycle。
- Portfolio Agent、Execution Agent、Risk Tool、Broker Tool：不參與本 Workflow。

## 執行頻率

- 預設為台北時間每週五盤後批次執行。
- 每次必須處理自上次成功觀察後所有尚未納入的完整交易日，不得只取排程當日。
- 排程頻率只控制何時計算，不改變 prospective_start、資料連續性或完成日數的計算。
- 週末、休市日或沒有新完整交易日屬正常等待，不視為失敗，也不得建立空回測。

## Observation 狀態版本

- `workspace/observations/<strategy-id>-<version>.yaml` 是既有 Observation 基準，不得再覆寫。
- 最新狀態由 `workspace/observations/states/<strategy-id>-<version>-<timestamp>.yaml` 的不可變鏈表示。
- 每個新 State 必須包含唯一 `state_id`、`immutable: true`，以及前一個 State（首版則為基準檔）的路徑與 SHA-256。
- 讀取狀態時，依 `supersedes` 鏈與時間戳選出可驗證的最新 State；不得只憑檔名時間排序忽略鏈結。
- 每次成功批次、正常等待或失敗後若需更新狀態，一律新增 State，不得修改任何已被 Memory Index 引用的舊檔。

## Runtime 契約

1. 執行前呼叫 `backtest fingerprint --engine <engine_id>`。
2. Fingerprint 必須與版本化 Protocol 凍結值完全一致；不一致時立即停止該策略。
3. 整個 `backtest.py` 與整個測試檔的雜湊只作 Evidence，不得取代 Engine Fingerprint。
4. Fingerprint 所登錄的任一實作元件或 Golden Test 缺失時必須 fail-closed。
5. Engine Fingerprint 改變時，必須先使用 `prospective_start` 以前的固定資料做相容性重現：
   - 結果完全一致時，可由新 Protocol 保留原 prospective_start。
   - 結果不一致時，必須由 Validation Agent 判定重設起點、終止觀察或建立新策略版本。
6. 不得使用 prospective_start 之後的績效來放寬門檻或宣告 Runtime 相容。

## 每週批次流程

1. 讀取 Observation 基準、`workspace/observations/states/` 中最新且鏈結可驗證的 State，以及其版本化 Protocol。
2. 驗證 Strategy、Config、Protocol 與 Engine Fingerprint 的 SHA-256。
3. 以 `market data status --product TX` 確認最新不可變資料分區；必要時只透過 Market CLI 同步。
4. 若有尚未處理的完整交易日，使用狀態檔指定的固定 Config 呼叫 `backtest run`。
5. 不得改參數、縮短失敗期間、刪除虧損交易或改變 Regime 規則。
6. 將所有新完整交易日的資料截止點、Run ID、完整往返、主要績效與 Regime 曝險寫入 `workspace/observations/runs/`。
7. 新增不可變 Observation State，保存資料截止日、最新成功 Run 與累積狀態；不得覆寫基準、舊 State 或既有不可變 Run。
8. 只有取得實際Provider Usage Evidence或發生明確成本異常時才記錄成本；不建立全為`null`的例行Observation。

## 失敗與異常紀錄

下列情況必須在停止後留下可稽核證據，不得只寫入成本觀察：

- Runtime、Strategy、Config、Protocol 或 Context 雜湊不符。
- Golden Test 失敗或 Fingerprint 元件缺失。
- CLI 回傳非預期錯誤或缺少必要能力。
- 資料完整性、Regime 禁令或持倉契約完整性失敗。

至少建立或更新：

- `workspace/incidents/`：失敗原因、影響範圍與處置。
- `workspace/runs/`：本次停止點與所有已完成檢查。
- `workspace/handoffs/`：只有Runtime損壞、資料污染、權限錯誤、重大跨角色阻塞或正式Release時才建立；普通策略淘汰直接使用Observation或Run交接。
- `workspace/tool-gaps/`：僅在 CLI 確實缺少契約能力時建立。

## 重新驗證觸發條件

同時滿足版本化 Protocol 的條件時，只能提出「建立新 Validation Cycle」的待批准事項。現行策略保留：

- 自 `prospective_start` 起至少 252 個完整交易日。
- 至少 10 次完整往返交易。
- Strategy Library 與固定 Config 雜湊未改變。
- 沒有禁止或 uncertain Regime 曝險。

達門檻不代表策略自動通過，也不會自動進入 Paper 或 Live。原本的 `needs_revision`、失敗 Gate 與歷史限制永久保留；若日數達標但交易不足，繼續觀察，不得為提高活動量而改規則。

## Decision Effect

- automatic_validation: forbidden
- automatic_paper_promotion: forbidden
- automatic_live_promotion: forbidden
- portfolio_decision: false
- risk_or_broker_use: forbidden
- changes_current_experimental_paper: false
