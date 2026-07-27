---
tool_gap_resolution_id: tmf-day-price-shock-cross-session-reversal-engine-resolution-20260727
created_at: 2026-07-27T23:43:30+08:00
reported_by: Platform Tool Agent
status: resolved
engine_version: 1.20.0
engine_id: tx-day-price-shock-cross-session-reversal
engine_fingerprint: 11e327d7f71708eb236492d1dc4475f5befe0ec67edd4de3e902f5d6d75e79c8
resolves:
  path: workspace/tool-gaps/2026-07-27-tmf-day-price-shock-cross-session-reversal-engine.md
  sha256: cb6f2ee896d1492cd952b990ef7bcf6a681949f267a98998cebccc16bf81a177
---

# TMF價格衝擊跨Session Engine缺口解決紀錄

## 已建立能力

- 新增獨立`tx-day-price-shock-cross-session-reversal` Engine，不改寫既有05:00歸零Engine。
- 訊號日同一明確near契約於夜盤15:00進場，最晚於下一完整日盤13:45歸零。
- 分列夜盤、05:00至08:45閉市跳空及下一日盤損益，另保存相同訊號05:00歸零基準及增量損益。
- 夜盤與下一日盤可執行保護性停損；閉市跳空穿越停損時以下一日盤實際open保守成交。
- 週末、長假、換月、到期不安全及契約不一致固定維持現金。
- 有效部位缺少任一必要OHLC時，以`cross_session_contract_price_missing`建立不可變Failed Run。
- Signal Runtime不讀未來執行價格，明確輸出05:00後目標部位與下一日盤歸零。

## 驗證

- Backtest Tool：76項測試通過。
- Strategy Tool：23項測試通過。
- Engine Fingerprint：`11e327d7f71708eb236492d1dc4475f5befe0ec67edd4de3e902f5d6d75e79c8`。
- Repository Audit：1,337項檢查、0個新失敗；4個既有歷史缺口維持不變。

## 權限效果

缺口解決只代表CLI可研究與重現此行為。它不建立Candidate、不改變策略生命週期、不授權Paper、Risk、Broker或Live。

