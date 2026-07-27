# 2026-07-27 Directional Carry 前瞻觀察補跑

## 結論

Runtime 相容性驗證通過後，0.1.0 與 0.2.1 已使用同一份固定 Config 補跑自 2026-07-24 起的可用完整交易日。兩版本本次皆維持現金，原因是到期安全規則，不是 Runtime 錯誤。

## Runtime 修復證據

- Engine：`tx-directional-carry`
- Engine Fingerprint：`eaa917c9e48a76c288dccd0504671c4ee863d418b7a0c4a2c696bffd7af9466d`
- 相容性證據：`workspace/observations/compatibility/2026-07-27-backtest-engine-1.18-shadow-compatibility.yaml`
- 相容性結果：0.1.0 與 0.2.1 的事前樣本均為逐欄完全重現
- prospective_start：保留 `2026-07-24`

## 0.1.0

- Backtest Run ID：`bt-f7d3d53575c65818e182`
- Artifact SHA-256：`ee6e3a97b160c077fc67b2c57fa3dedac35573deccb9d4f8b40ab417ffedd07f`
- 前瞻完整交易日：1
- 完整往返：0
- 總損益：0 點
- 市場曝險比率：0
- 現金比率：1
- 禁止 Regime 曝險：0
- uncertain Regime 曝險：0
- 到期安全現金觀察：1

## 0.2.1

- Backtest Run ID：`bt-a02664e0d97674da0fee`
- Artifact SHA-256：`359683787926d44967cbdbe605ad3b61d13ee502dc7bb199564ad54498cf7738`
- 前瞻完整交易日：1
- 完整往返：0
- 總損益：0 點
- 市場曝險比率：0
- 現金比率：1
- 禁止 Regime 曝險：0
- uncertain Regime 曝險：0
- 到期安全現金觀察：1

## 比較與 Gate

- 本次兩版本結果相同，尚無新增版本差異資訊。
- 0.1.0：1／252 個完整交易日、0／10 次完整往返。
- 0.2.1：1／252 個完整交易日、0／10 次完整往返。
- 重驗門檻尚未達成，不提出新 Validation Cycle。
- 本次沒有呼叫 Portfolio、Risk、Broker，沒有產生 Paper、Simulation、Live 或任何委託。
