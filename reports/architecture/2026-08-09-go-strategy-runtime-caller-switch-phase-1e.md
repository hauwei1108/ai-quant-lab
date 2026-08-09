# Go Strategy Runtime Caller Switch Phase 1e

## 結論

Go 歷史期限結構／trailing Regime Repository Adapter 與 `strategyengine.Request` builder 已完成，`quant-runtime run-integrated` 的策略訊號 Caller 已由 Python `strategyeval` 切換至 Go `strategyengine`。Python 實作仍保留為 Oracle，不再是主要訊號計算者。

目前狀態為 `offline_milestone_verified`；沒有啟用或變更 Automation、Paper、Live、Risk、Broker 或正式部署。

## 實作結果

- Repository 只讀取 repository-bound frozen Strategy、State、Config、Product Spec、Regime Spec、官方日曆與 manifest-bound JSONL。
- 所有 manifest 與 dataset 均驗證 SHA-256；路徑逃逸、符號連結逃逸、資料缺失或契約不一致均 fail closed。
- 歷史觀察只使用 `as_of` 當日以前資料，Regime 為 trailing-only。
- 五個 Go 引擎均能由 frozen repository inputs 建立 Request。
- 引擎與 Session 強制綁定；跨年度 cross-midnight 額外載入並綁定下一年度官方日曆。
- Runtime build dependency graph 包含 `strategyengineadapter`，不包含 `strategyeval`。

## 策略現況

### Fact

- 策略 Registry 共 21 個版本、16 個唯一策略 ID、10 個 engine family。
- Lifecycle 分布：12 個 `backtested`、3 個 `experimental_paper`、5 個 `idea`、1 個 `validated_candidate`。
- 三個 `experimental_paper` 策略為：`tmf-day-price-shock-night-reversal`、`tmf-prior-day-carry-intraday`、`tmf-prior-day-price-shock-intraday-reversal`。
- 現行 day Context 只授權：`tmf-prior-day-carry-intraday` 與 `tmf-prior-day-price-shock-intraday-reversal`。
- Go Runtime 已支援五個 engine family：Directional Carry、Prior-day Carry、Prior-day Price Shock、Day Price Shock Night、Day Price Shock Cross-session。
- 尚未移植至 Go Runtime 的既有 family：High-volatility Breakout、Sideway Confirmed Reversion、Sideway Mean Reversion、Term-structure Carry、Trend Following。

### Recommendation

近期不應以大量新增策略為優先。主要缺口是既有策略成熟度、分散性與 Go Runtime 覆蓋率。下一批建議優先評估並移植既有 TMF High-volatility Breakout 與 Sideway Confirmed Reversion，再評估建立 TMF Trend Following 版本；新策略只應用來填補已證明的 Regime 或報酬來源缺口，不宜再堆疊 Carry／Price-shock 參數變體。

### Human Decision

本里程碑沒有新增、升級、授權或刪除任何策略。是否採納上述優先順序，仍需由使用者另行批准。

## 驗證

- 受影響 Go packages 與公開 seam tests：通過。
- 兩個現行 day 策略的 Go Repository 結果與 Python Oracle exact values：通過。
- `go test -count=1 ./...` 與 `go vet ./...`：通過。
- Python Directional Carry Oracle：12 cases，`status=pass`；兩個現行 day 策略的 Repository exact-value Oracle：通過。
- CLI contract baseline：2 tests，通過；本批 YAML／JSON：5 個 Artifact，解析通過。
- 機密、禁止檔案、超大檔與 staged diff 掃描：通過。
- Repository audit：2,752 checks、0 failures、143 個既有非阻塞 legacy gaps；Artifact SHA-256 `d3884325510cc229598d624c6ff020532164f313ba4c5be714dc05c334f8d253`。
- Standards Review：Luna `019fe54b-5228-7061-83a1-1e7d46359b57`；發現項已修正。
- Spec Review：Terra `019fe54b-55dd-78a2-94c3-ac1e3eb55f62`；發現項已修正。

## 邊界

此成果只完成離線 Caller 切換。任何 Automation、Paper、Live、Risk、Broker 或正式排程接入仍屬 `operational_release`，必須另行通過 Operational Preflight 與獨立 Operational QA。
