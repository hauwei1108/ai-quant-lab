# TMF夜盤盤前 Workflow

## 目標

在完整日盤結束後、夜盤15:00前，使用獨立夜盤Context完成Regime、凍結策略Signal與Portfolio計畫；此階段不先假定成交，也不使用尚未開始的夜盤價格。

## 固定Context與時間

- Context：`workspace/context/experimental-paper-tmf-night-1.0.0.yaml`
- 首個完整週期：2026-07-28
- 盤前時間：交易日14:15
- 訊號截止：同交易日13:45完整日盤
- 執行時段：15:00至次日05:00
- 04:55開始強制歸零，05:00後不得有部位

## 步驟

1. 驗證Context、Investment Mandate、Risk、Paper Broker、Model Routing、AI Cost、Strategy Library、State、Config及Qualification的SHA-256。
2. 以`memory index`與具14:15以前截止時間的`memory recall`提供歷史異常；Memory不得改變當日規則。
3. 以Market CLI同步並驗證同交易日完整日盤，建立`Bull／Bear／Sideway × High／Normal／Low` Regime。日盤未完整或Regime不確定即現金。
4. 只對`tmf-day-price-shock-night-reversal 0.1.0`執行`strategy evaluate --purpose paper`；Signal必須聲明同交易日夜盤15:00至05:00、同一明確契約、未讀取未來價格。
5. Portfolio Agent依Signal與Regime決定現金或最多一口TMF計畫。不得因歷史空方弱勢臨時刪除空方規則，也不得事後挑參數。
6. 若Signal為現金，封存Portfolio cash決策與Impact Scan，夜盤連續曝險Monitor維持暫停；仍保留15:00與04:55固定狀態閘門。
7. 若Signal非現金，只封存待15:00重新定價的Portfolio意圖；不在夜盤開始前建立Risk Authorization或假設成交。
8. 產生盤前Run、Handoff、Report與AI Cost Observation。正常結果不寄Email；異常依Report Outbox與Gmail回執流程處理。

## Fail-closed

Context混用、日盤未完整、夜盤Summary被誤當已完成、策略資格或雜湊不符、Signal契約不明、模型路由錯誤時停止，不建立新風險。
