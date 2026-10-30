# 回測

先讀 `tools/backtest/CLI.md` 與 `rules/research-sample-recency.md`。本機 Run 一律是探索；什麼才算正式證據，以 SKILL.md「升級邊界」為準。Backtest CLI 只執行已凍結的策略或研究假說，不提出假說、不調參、不宣告合格。

## 先分流

跑之前先決定是哪一種，Artifact 與交接都要明確標示。

| | 正式 Backtest | 探索損益 `exploratory_performance_screen` |
| --- | --- | --- |
| 對象 | 已 `strategy register` 的 Candidate 與版本 | Coverage 未達正式門檻的凍結 Research Hypothesis |
| 命令 | `backtest run --strategy <id> --version <version> --data <product> --config <file>` | `backtest run --hypothesis-file <file> --data <product> --config <file>`，Artifact 標記 `exploratory_performance_screen_only` |
| 參數 | 可用 `backtest compare` 比較事前固定的合理參數範圍 | 禁止參數比較；同一凍結假說與資料版本只執行一次 |
| 交接 | Run 證據交給驗證 | 只回到研究分類；不得送驗證、不得宣告合格 |

探索損益的進入條件、揭露項目與分類（含零筆完整往返記為 `not_measurable`），以 `rules/research-sample-recency.md`「探索損益與正式 Coverage 分流」為準。探索損益不得開啟 final holdout、比較參數、呼叫驗證、建立 Strategy 或改變舊 Reject。

## 執行前檢查

- 資料完整性、交易時段、日夜盤規則、契約轉倉，以及手續費、交易稅、滑價等成本假設。
- 只用 Candidate 事前凍結的參數空間；超出範圍就停止，不臨時調參。
- 使用 Regime 時，確認規格版本存在，歷史標記只用當日及以前的資料。歷史 Regime 由 Backtest Tool 依版本化規格計算；每日實盤 Regime 不屬於研究流程。
- 先固定測試設計。前瞻 Shadow 另依 [shadow.md](shadow.md) 先核對 Engine Fingerprint，完全相符才可 `backtest run`。

## 輸出

- 保存完整 Run ID、策略與資料版本、參數、Regime 規格版本、成本與失敗原因。保留全部結果，不只保留最佳結果或最佳參數。
- 各 Regime 的觀察數、曝險與績效分開列出，不只回報全期間績效。
- 舊資料機制／壓力結果與近期時間序 OOS 結果分開保存，不用全歷史合計掩蓋近期 Edge 衰退。最後未看窗口只有原策略不變、且前一階段達標時才開啟一次。
- 有狀態策略先核對進場、持有、退出的優先序與禁止同期間反手，再逐筆保存完整往返、持有期間與退出原因，並證明退出當期沒有反手。

## 散戶七關

Owner 2026-10-30 決定：本系統是散戶交易系統，研究判定以 crypto-quant-lab 的七關為底，改成台指期的節奏，不追求機構級門檻。每個樣本外結果（正式 Backtest 與探索損益都算）用 `backtest retail-gates --run <樣本外> --stress-run <加壓成本> [--in-sample-run <樣本內>]` 計算，結果寫進研究週期紀錄。

| 關卡 | 門檻 | 效果 |
|---|---|---|
| 往返數 | ≥12；8～11 為證據偏少；<8 | 擋人；8～11 可標註後繼續，<8 只當研究線索 |
| 淨損益 | > 0 | 擋人 |
| 加壓成本後淨損益 | > 0 | 擋人 |
| 拿掉最大贏家後淨損益 | > 0 | 擋人 |
| Profit factor | ≥ 1.1 | 只揭露 |
| 最大回撤 | 以每口新台幣與計畫虧損（4,000）次數揭露 | 只揭露 |
| 每日報酬 bootstrap 95% 下限 | > 0 | 只揭露 |
| 樣本外 Sharpe ÷ 樣本內 | ≥ 0.3 | 只揭露 |

- 研究週期可以事前訂得更嚴，不能更鬆；看結果後不得改門檻。
- 擋人關卡不及格的結果不得升級為正式候選；只揭露的關卡不及格要在結論寫出，但不單獨淘汰。
- DSR、PBO 這類多重比較校正只在 Live readiness 使用，研究階段不當關卡。
- 七關不改變 `rules/` 的 Validation 與暫定 Paper 准入；那兩者是否套用另由 Owner 決定。

## 失敗

- 可以判定回測無法執行或設計有污染。
- CLI 未實作、資料版本不明、Fingerprint 不符或存在未來資訊：標記失敗並停止。Backtest CLI 不可用時記錄 Tool Gap。
- 已分類的完整性硬失敗會產生 `status=failed` 的不可變 Run，績效欄位為空，不得虛構績效；後續處理見 `tools/backtest/CLI.md`「完整性失敗 Run」。
- 失敗的確定性 Gate 短路下游工作；沒有計畫的重試最多一次。
- 回測不得修改驗證門檻，也不得批准策略。

## Development

- Paper 主機 Development 環境的 `backtest run`（Owner 以 `aiql-agent-paper run-tool` 執行）會把 Run 的最小摘要寫入 append-only 試驗紀錄，見 [trials.md](trials.md)。
- 用 `backtest export --run <run_id> --chunk <n>` 分段取回 Artifact，重組後核對原始檔 SHA-256，再綁進研究週期紀錄。
