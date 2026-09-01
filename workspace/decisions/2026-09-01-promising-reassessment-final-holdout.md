# 電子／金融相對強弱一次性 Final Holdout Confirmation

日期：2026-09-01

Owner 批准先停止擴大舊策略重審，對目前最強的
`twse-electronic-financial-relative-strength-sideway-reversal@0.1.0` 使用完全相同規則，一次性開啟
2025-08-20 至 2026-08-19 的原封存歷史。

開啟前固定通過標準：至少20筆完整交易；6與8點單邊成本後均為正；6點成本移除最大贏家後仍為
正；long或short任一方向達10筆時該方向6點成本後不得為負；完整性錯誤為零。

通過只允許依相同資料契約、參數、成本與樣本用途進 AWS Development 正式重跑。失敗或樣本不足
即停止，不改分位、方向、Regime、日期、成本或持有期。這項決定沒有 Strategy、Paper、Risk、
Broker、Execution 或 Live 效果。
