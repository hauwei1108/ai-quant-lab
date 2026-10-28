# 方案：類股相對強弱 0.1.2，讓 Paper 與回測同一套判斷

狀態：**完成**（Owner 2026-10-27 合併 PR #150 核准；2026-10-28 Development 重跑通過門檻並完成 provisional 准入，Paper 切換另由 Owner 決定）。本檔只是 plan-change 方案，不是 Decision，不授予任何 Paper／Live、Risk 或部署權限。

實作備註：第 3 節第 1 步沒有另包 `FrozenStrategy`／`CausalView` 物件，而是讓回測與 Paper 訊號都呼叫同一個函式 `_relative_reversal_decision`。`CausalView` 的日期字串過濾遇到格式不良的資料列時行為會和 0.1.x 不同，共用函式則完全保留原判斷；完成條件 1 的「同一個判斷、每天相同」由 `SectorRelative012ReplayParityTests` 驗證。

來源：issue #143。Owner 2026-10-27 選了「出 0.1.2 讓 Paper 跟回測一致」。統一策略介面方案（`workspace/plans/2026-10-27-unified-strategy-interface.md`）PR 2 已把兩邊共用的百分位與 Regime 規則抽成一份（#144），剩下三項差異只能靠新版本消除，因為改了就是策略行為改變。

## 1. 目標與完成條件

一句話目標：發行 `tmf-sector-relative-sideway-reversal-provisional@0.1.2`，讓 Paper 訊號與回測對每一天呼叫同一個 `decide()`，並用新版本重跑 AWS Development 證據、完成 provisional Paper 准入；0.1.1 的歷史證據與目前的 Paper 設定不動。

可觀察的完成條件：

1. 0.1.2 的回測與 `backtest signal` 都經由 `strategy_api` 註冊的同一個策略物件做進場判斷；逐日重播測試對**每一天**（不再排除任何日子）得到相同方向、契約與理由，CI 綠燈。
2. 0.1.1 與 0.1.0 的回測與訊號輸出逐位元組不變（golden 比對）。
3. 真實資料的 Development baseline（每邊 6 點）與 stress（每邊 8 點）在 0.1.2 上重跑成功，結果寫進新研究批次的 `aws-development-evidence.yaml`，並照 0.1.1 的准入門檻判定：stress 淨損益為正、拿掉最大贏家後仍為正、無隔夜部位、每天最多一次來回。
4. 0.1.2 已登錄（`strategies/library/…/0.1.2.yaml`、`strategies/state/…/0.1.2.json`、`workspace/validation/provisional-paper/…-0.1.2.json`）。不通過門檻就停在這裡，結論寫「不准入」，0.1.1 照舊。
5. 把 Paper 從 0.1.1 換成 0.1.2 **不在**本方案內：Paper 目前停止中，切換是 Paper Release，由 Owner 另外決定並用 `/deploy`。

## 2. 三項差異與 0.1.2 的統一方向

| 差異 | 0.1.1 回測 | 0.1.1 Paper | 0.1.2 兩邊 | 誰變 |
| --- | --- | --- | --- | --- |
| 到期日門檻 | 訊號日**和**執行日剩餘交易日都要 > 3 | 只看訊號日 > 3 | 執行日 > 3 | Paper 變嚴（每月最多少 1 天） |
| TX Regime 相隔天數 | 取前一個 TMF 交易日對應的 TX Regime，不檢查相隔 | 最後一筆 TX 距訊號日 > 4 日曆天就 cash | 相隔 > 4 日曆天就 cash | 回測變嚴（長假後第一天） |
| 開盤跳空閘門 10% | 沒有 | 08:46 開盤相對前收超過 10% 同向跳空就 cash | 兩邊都套用 | 回測變嚴（實務上幾乎不觸發，TMF 漲跌停就是 10%） |

三項都是往「比較保守」統一，所以預期 0.1.2 的回測筆數小於或等於 0.1.1 的 33 筆，不會多出新的交易。

Paper 端怎麼知道執行日剩幾天：`apply_contract_expiry_calendar` 依資料中的日盤交易日逐日遞減 1（`backtest.py:12622`），執行日就是訊號日的下一個交易日，所以執行日剩餘天數 = 訊號日剩餘天數 − 1。0.1.2 的規則寫成「訊號日剩餘天數 − 1 > 3」，不讀任何執行日資料。

## 3. 做法

1. **程式**（`tools/backtest/lib/sector_leadership_intraday.py`）：新增 0.1.2 的策略物件，實作 `strategy_api.FrozenStrategy`（`validate`／`execution`／`decide`），`decide(view)` 只讀 `CausalView` 在 08:47 前看得到的資料（含 08:46 開盤價做跳空閘門）。0.1.2 的 `evaluate_sector_relative_reversal_intraday` 與 `evaluate_sector_relative_reversal_signal` 都改呼叫它；0.1.0／0.1.1 的路徑保持原樣（golden 鎖住）。
2. **測試**：`SectorRelativeReplayParityTests` 加 0.1.2 版本，不排除任何日子；三項差異各一個直接測試。
3. **研究批次**：新建 `workspace/research/cycles/research-20261027-sector-relative-0.1.2/`，含 hypothesis 0.1.2（凍結參數與 0.1.1 相同，只改上面三項規則）、method notes、candidate。研究前先宣告試驗（`trial_declared_before_backtest: true`）。
4. **Development 重跑**：照 `docs/operations/paper-host.md`，研究在 Paper 主機的 Development container 盤後執行，Agent 不直接操作主機。我準備好 `run-tool` 請求（baseline、stress 各一筆），由 Owner 在主機執行 `sudo aiql-agent-paper run-tool <請求>`，把 `/srv/aiql/development/exports` 的結果取回；我核對 SHA-256 後寫 `aws-development-evidence.yaml`。
5. **登錄與准入**：通過門檻後用 `strategy` CLI 登錄 0.1.2，寫 provisional Paper admission。
6. Fingerprint：這個 Engine 沒有登錄 Engine Fingerprint，不受影響。

不做：Paper 切換、改 Go Runtime、改 Risk 上限或停損點數、刪 0.1.1 程式（0.1.1 仍是目前登錄的 Paper 版本；退役時才刪）。

## 4. 估工

| 項目 | 時間 |
| --- | --- |
| Agent 開發（程式、測試、研究批次文件、登錄） | 約 3 小時 |
| Owner 在 Paper 主機執行兩筆 `run-tool` 並取回結果 | Owner 約 10 分鐘操作，等待時間看 Owner 何時方便 |
| 交易時段觀察 | 不需要（准入只用歷史證據；Paper 觀察要等切換） |

## 5. 未知與風險

- 0.1.2 的回測若剛好把某些大贏家排除（長假後第一天），可能不再通過門檻：結果照實記錄，不調參數重試。
- Paper 主機的 Development container 是否已有 2024-07 起的 TMF 分鐘、TWSE 類股與 TX 日線資料：`UNKNOWN`，開工時先用一筆唯讀 `run-tool` 確認；缺資料就停在第 3 步並回報。

## 6. Rollback

所有變更都是新增版本與新增檔案；0.1.1 程式、設定與證據不動。撤回只需 revert 本方案的 PR。
