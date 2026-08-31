---
strategy_id:
version:
stage: idea
created_at:
owner:
candidate_schema_version: 5
strategy_role:
---

# 策略名稱

## 可否證假設

## 商品與時間尺度

## Regime 規格

## 適用與禁止 Regime

## Regime 改變、訊號衝突與現金退路

## 最低 Market Agent 信心

## 規則草案

## 參數範圍

## 成本與轉倉假設

## Regime 覆蓋率預檢

`research_coverage.minimum_eligible_regime_observations` 不得低於12，並在正式登錄前引用
`backtest coverage` 的雜湊綁定 Evidence。現行 Evidence 僅支援日盤訊號至日盤執行；若策略
在夜盤或跨 Session 執行，必須先取得同一明確契約的 Session 交集 Coverage CLI，否則標記
Tool Gap 並停止，不得以日盤觀察登錄。

Coverage 未達正式門檻時不得登錄本 Candidate；若資料完整、沒有未來資訊且原凍結規則可重建
完整往返，只可另以凍結 Research Hypothesis 對已公開區間執行一次無資格效果的探索損益。

## 失效條件

## 證據索引
