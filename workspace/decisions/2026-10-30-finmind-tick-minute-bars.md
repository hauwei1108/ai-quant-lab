---
decision_schema_version: 1
decision_id: finmind-tick-minute-bars-20261030
date: 2026-10-30
owner: Repository Owner
status: approved_for_research_data_only
decision_source: On 2026-10-30 the Owner asked in the project thread 研究可用策略 "Bear 候選要的分鐘 K 棒資料從哪裡來? finmind拿不到?" and confirmed "本機沒有" (15:09–15:10 Taipei), then merged PR #210, which carried the plan workspace/plans/2026-10-30-finmind-tick-minute-bars.md (15:41 Taipei).
authority_effect: no_change_to_paper_or_live_authority
investment_decision: false
risk_approval: false
execution_authorization: false
live_effect: none
---

# 用 FinMind 逐筆資料建 TX／TMF 日盤分鐘 K 棒（研究資料）

## Owner 決定（2026-10-30）

1. Market CLI 新增研究用唯讀資料集 `market data sync --source finmind --dataset futures-kbars-from-tick --product TX|TMF`：以 FinMind `TaiwanFuturesTick` 每個交易日一次請求，決定性算出近月／次月日盤分鐘棒，存 `workspace/data/market/finmind/FuturesKbars1mFromTick/<TX|TMF>/`，形狀同 Shioaji `FuturesKbars1m`，來源欄位、目錄與 Manifest 明寫 FinMind。只存分鐘棒，不存逐筆。聚合規則固定在方案 §4.2 與 `tools/market/CLI.md`。
2. **證據地位（方案 D1 選 (a)）**：FinMind 衍生棒只算探索證據。`backtest run --minute-source finmind-tick` 只接受凍結 Research Hypothesis，Artifact 標 `minute_market_evidence_ceiling=exploratory_only`；Strategy Library 的 `--strategy` 執行與 Risk CLI 的 Paper 候選評估只認 Shioaji 來源。要用它做暫定准入的凍結重跑，需另一次 Owner 決定。
3. 回補範圍：TX 2021-01-04 起、TMF 2024-07-29 起，到 2026-10-28；在 Paper 主機 Development container 以 `run-tool` 執行，只在日盤之外（台北 14:30 後或 08:00 前），每批最多 14 個日曆日。不碰 Paper、Live、Risk、Broker、Host Broker 或秘密檔。
4. 驗證門檻：與 Shioaji `futures-kbars` 重疊的近 30 個日曆日逐根比對，同一分鐘標記的 OHLC 必須完全相同、Volume 對應必須是常數並寫進 Manifest `derivation.volume_basis`；不成立就停下回報，不以「大致相同」放行。比對結果寫進 `workspace/research/cycles/research-20261030-bull-bear-day-candidates/data/finmind-tick-minute-bars-validation.yaml`。
5. **一次主機操作（方案 D2）**：新 CLI 進 Development 需 Owner 在 Paper 主機執行一次 `sudo aiql-agent-paper release-development <image>`；Agent 在研究機建映像並 `import-release` 後給出精確指令。

## 明確不包含

夜盤分鐘棒、其他商品、保存逐筆原始資料、SponsorPro 全市場 Parquet 路線、Go Runtime 讀分鐘棒、任何 Paper／Live 訊號、Risk CLI 接受 FinMind 衍生證據、Shioaji 分鐘棒的回補、研究批次 1 本身的回測與結論。

## 狀態

- 2026-10-30：決定記錄；實作 PR #212 已合併（main c030d94），映像 17:00 Taipei 以 `release-development` 進 Development。
- 2026-10-30 17:30 Taipei 重疊比對（TX、TMF 各 16 個共同完整日、各 4,800 根；結果 `workspace/research/cycles/research-20261030-bull-bear-day-candidates/data/finmind-tick-minute-bars-validation.yaml`）：TX OHLC 4,800 根全同；TMF 只有 2 根 13:45 收盤價差 1 與 14 點；Volume 比例 Shioaji／FinMind = 1/2（TX 4,796 根、TMF 4,776 根恰為 1/2，其餘差 1–8 口）。據此把 `volume`、`amount` 改為除以 2（b6f3f6f）。到期日 2026-10-21：Shioaji R1 08:46–13:30 是到期月 202610（285 根）、13:31–13:45 是 202611，R2 同時從 202611 換到 202612；FinMind 衍生棒改成同樣在 13:31 那根盤中換月（第二次修正）。除以 2 後重抓 10 月再比對：非到期日 4,800 根 Volume 全部相等。驗證門檻第 4 條的「OHLC 完全相同」在 TX 成立；TMF 的 13:45 收盤撮合那根不保證相同，列為已知偏差，不影響 D1 的探索證據地位。
- 修正前以舊規則寫入 Development 的 4 個 2026-10 分批（volume 未除 2、缺 10-21）由 Owner 刪除整個 `FuturesKbars1mFromTick` 目錄後重抓（17:29 Taipei）；第二次修正（2982975）部署後 Owner 再刪整個目錄（19:28 Taipei），10 月四批重抓並第三次比對：TX R1 5,100 根 OHLC 全同（含 10-21 的 300 根，285 根 202610＋15 根 202611）、R2 全同；TMF 只剩已知的兩根 13:45 收盤；Volume 相等率 99.9%。驗證門檻通過，19:45 Taipei 開始回補（先 TMF 2024-07-29 起，再 TX 2021-01-04 起）。
- 2026-10-30 22:05 Taipei 回補完成（TMF 57 批、TX 150 批，全部成功，每批 ≤14 個日曆日，透過 SSM `run-tool` 連續送出；20:10–20:25 因 AWS 連接器工作階段過期中斷一次，Owner 把 AdministratorAccess 權限集改為 12 小時後續跑）。Development `market data status --dataset futures-kbars-from-tick`：TX 2021-01-04～2026-10-28 共 1,408 個完整日、733,791 列、152 個分區；TMF 2024-07-29～2026-10-28 共 544 個完整日、321,689 列、59 個分區。`excluded_signal_dates` 兩商品各 2 天：2025-04-07、2025-04-10（跌停鎖死日，成交分鐘不足 300 根：TX 103／90 根、TMF 205／210 根），回測自動跳過。已通知研究串「研究可用策略」可 `research-export` 取用。
- 2026-11-01 11:10 Taipei 夜盤回補完成（Owner 2026-10-31 同意的夜盤方案 `workspace/plans/2026-10-31-finmind-tick-night-minute-bars.md`；`--session night`，main 84f6dd9，Development 映像 3ff37cbf；補值上限依 Owner 2026-10-31 17:11 為 60 分鐘）。TX 2021-01-04～2026-10-29 共 1,395 個完整夜，排除 16 夜（1.1%，全是 `incomplete_session`：美國休市或聖誕前後的薄量夜，2021-01-18、2021-09-06、2021-11-25、2021-12-24、2022-04-15、2022-12-26、2023-04-07、2023-05-29、2023-06-19、2023-07-04、2023-12-25、2024-12-25、2025-01-09、2025-04-18、2025-11-27、2026-09-07）。TMF 2024-07-29～2026-10-29 共 547 個完整夜，先前 10 分鐘規則排除的 14 夜用 60 分鐘規則重跑後全部寫入，排除 0 夜。每批 ≤91 個日曆日、一次一個 SSM `run-tool`、每批約 10 分鐘；2026-10-31 20:54 AWS 連接器過期中斷一次，資料未遺失。寫入的每個夜盤近月開高低收都等於 FinMind 日線 `after_market` 列（沒有 `daily_mismatch`）；量 TMF 比日線低 0～0.2%，TX 最多低約 925 口，從不高於日線。已知缺口：`market data status --session night` 的 `excluded_signal_dates` 會連同已被後來快照補回的舊排除夜一起列出（TX 列 52、實際 16；TMF 列 14、實際 0），以 `complete_day_count` 與本段為準。結果另記在驗證檔 `night:` 段。
