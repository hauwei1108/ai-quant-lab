# Tool Gap：Sideway 法人分歧事件次數檢查

狀態：`resolved_2026-08-24`

## 白話說明

現有資料只留下外資與投信「同時買」或「同時賣」的股票；兩者意見相反的股票在整理時已被排除，
因此無法用舊檔案回答新策略一天有沒有發生。舊檔也只到 2018 年，不符合本輪優先檢查近期市場的要求。

## 原生缺口證據

2026-08-24 15:16:16+08:00 以凍結產品名稱執行正式 `market data sync --dry-run`；run
`995978c5ea8848488d81720d0195e5d7` 在下載前回覆 `capability_unavailable`。目前沒有事件數、沒有損益，
也沒有 Strategy Library 或 Paper 效果。

## 所需最小能力

- Market CLI 新增 Research-only 產品 `TAIWAN-FOREIGN-TRUST-DISAGREEMENT-BREADTH`。
- 對每個四碼證券只接受同日同時有外資與投信、且兩者淨額都不為零的資料。
- 保存同向家數、分歧家數；分歧狀態固定為「分歧家數大於同向家數」。
- 只下載 2019-01-02 至 2025-08-19；2025-08-20 之後維持封存。
- 資料完成後，Backtest CLI 只數 Sideway 中可在下一完整日盤反向交易的事件，不計算績效。

## 邊界

- 沿用既有 FinMind Sponsor Token 與原始法人資料集；不新增 Provider、Secret 或帳戶能力。
- 不保留個股逐筆原始回應，只保留每日不可變彙總與 manifest。
- 不搜尋參數、不設分位數、不改成 Bull／Bear，也不把法人分歧方向改成順勢。
- Coverage-only；不支援 Signal、Paper、Risk、Broker、Automation、Deployment 或 Live。

## 完成條件

1. 公開 Market CLI 與 Backtest Coverage seam 都以 red → green 測試驗證。
2. 只輸出事件總數、兩個近期窗口分解與完整性，不包含 PnL、Sharpe、勝率等績效。
3. 兩段各至少 40 次且合計至少 120 次，才交接績效回測。
4. 任一門檻失敗便淘汰，不降低門檻救援。

## 解決結果

使用者批准後，Market CLI 已新增每日外資／投信同向與分歧家數的 Research-only 不可變 Snapshot；
Backtest 1.69.0 已新增 Coverage-only Engine，只計算 Sideway 隔日反轉事件，不支援 `run` 或 Signal。

2026-08-24 對 2019-01-02 至 2025-08-19 執行正式 Coverage：共 267 個可執行事件，其中做多
131、做空 136；2019–2022 有 107 個，2023–2025-08-19 有 159 個。事前門檻為總數 120、每段
至少 40，全部通過。Artifact：`coverage/recent-pre-holdout.json`，SHA-256
`9bcbfc02c204898319e95a76cd291466067b1bcf146b143424059c33237cccbb`。

本步驟沒有計算績效，沒有打開 2025-08-20 之後的 final holdout，也沒有 Strategy Library、
Experimental Paper、Risk、Broker、Automation、Deployment 或 Live 效果。

## 後續有界擴充

Coverage 達標並完成 Strategy `idea` 登錄後，使用者另於 2026-08-24 明確選擇加入同一凍結規則的
Research-only `backtest run`。Backtest 1.70.0 因此可對已登錄的
`tx-taiwan-foreign-trust-disagreement-sideway-reversal@0.1.0` 計算固定日盤成本後績效；原 Coverage
結果與假說不改寫，仍不支援 Signal、Paper、Risk、Broker、Automation、Deployment 或 Live。
