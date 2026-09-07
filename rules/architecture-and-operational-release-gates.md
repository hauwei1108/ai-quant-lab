# 重大架構確認與營運發佈規則

## 重大方向需要人類確認

下列變更會改變資金風險或正式營運方式，實作前必須向基金經理人說明選項、代價與建議並取得明確決定：

- 市場、商品、券商或資產類別。
- Paper／Live權限、第一次入金或重大異常後恢復。
- 資金、口數、單筆損失、日損、回撤或保證金硬上限。
- 交易Runtime、正式部署、資料庫、不可逆Migration或外部CLI Contract。
- Agent可自主決定與必須通知／批准的權限範圍。

已批准Scope內可回復的Module內部實作、測試結構與局部資料格式，不需要逐項人類決定。

## Exposure Scope

- 策略與Qualification依實際Signal、Execution、Holding與Exit Exposure驗證。
- 純日盤歸零策略只需要日盤資料、成本、Risk、Broker與歸零證據。
- 跨夜、跨午夜、休市或週末持倉策略，才需要相應跳空、流動性、成本、保證金、監控、停損不可執行區間與Broker退出證據。
- 平台宣稱支援的Session能力，在平台Operational Release另行驗證，不得反向阻塞沒有該Exposure的策略。

## Operational Release觸發條件

先依 `rules/experimental-paper-fast-path.md` 判斷有界修復是否適用；符合全部條件的修復採受影響安全驗證與獨立檢視。本節的行為變更指實質新增或改變交易／風險能力。無法證明仍在原批准契約內時，不得使用修復路徑。

首次單日、固定單一策略日常 Experimental Paper，或 `rules/experimental-paper-fast-path.md` 定義的有界 Paper 策略名單，是刻意保留的例外：只依 `rules/experimental-paper-entry.md` 通過五條安全線、核心安全測試與同一雲端 Runtime 無委託演練，不要求完整 Operational QA，也不得宣稱 `operational_ready`。

除上述首次 Experimental Paper 外，變更可能造成下列任一副作用時才進入完整Operational Release：

- 送單、取消、成交、持倉、停損、強制歸零或Reconciliation行為改變。
- Risk Policy、Authorization或Broker Adapter行為改變。
- 正式Scheduler、Runtime身分、部署或恢復行為改變。
- Paper／Live權限或資金風險改變。

Qualification、未單獨完成 Paper 的策略、增加商品／Session、無界或盤中 Agent 選策略、提高硬上限、改變 Risk／Broker／Execution 行為及 Live 不得使用此例外；單純延長固定策略，或在同一 TMF 日盤與既有硬風險邊界內從已驗證 Paper 名單開盤前選一個策略，不自動升級成 Qualification Gate。

文件、報告、研究、成本紀錄、純測試重構、Agent交接格式與無交易副作用的Workflow調整，不因提到Paper、Risk或Broker就自動進入Operational Release。

## 最低發佈要求

1. 固定實際執行的binary/source、Runtime config、Context、Strategy、Risk、Broker與部署身分。
2. 執行直接相關測試、秘密掃描與Rollback檢查。
3. 依該Release宣稱的實際Exposure Scope執行正式Runtime Smoke、故障恢復與E2E。
4. 由未參與建置的Operational QA作出`passed`、`failed`或`unknown`判定。
5. `failed`或`unknown`不得啟用受影響的Canary或新風險。
6. Live仍需獨立Live Readiness、費率、策略Qualification、入金與人類批准。

離線測試、設定ACTIVE、Definition雜湊一致或互動式Shell不能冒充正式Runtime Evidence。

## 證據分級

- `offline_verified`：確定性測試通過。
- `configuration_verified`：活動設定與執行版本一致。
- `runtime_verified`：正式身分已執行並留下可驗證結果。
- `investment_validated`：策略Edge與Paper成交品質充分。

低層證據不得冒充高層證據；不確定時標記`UNKNOWN`。

## 安全優先

Scope、Runtime或Evidence不明時不得增加風險，但取消、停損、降低部位、強制歸零與Kill Switch不等待發布治理。
