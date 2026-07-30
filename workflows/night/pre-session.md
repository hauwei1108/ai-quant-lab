# TMF夜盤盤前 Workflow

## 目標

在完整日盤結束後、夜盤15:00前，使用獨立夜盤Context完成Regime、凍結策略Signal與Portfolio計畫；此階段不先假定成交，也不使用尚未開始的夜盤價格。

## 固定Context與時間

- Context：`workspace/context/experimental-paper-tmf-night-1.3.0.yaml`
- Protocol：`workspace/observations/protocols/tmf-night-price-shock-experimental-paper-v4.yaml`
- Engine Fingerprint：`acc2073d2cf70ff959aa6b735f845e406c6d7347d30f924b7ab95fb644f7f2f0`
- 修復後首個完整週期：2026-07-31
- 盤前時間：交易日14:15
- 訊號截止：同交易日13:45完整日盤
- 執行時段：15:00至次日05:00
- 04:45開始禁止新風險與歸零準備，04:50主要歸零，04:55獨立安全檢查，05:00絕對零曝險

## 步驟

1. 依`workflows/governance/automation-validation.md`以本夜盤起始交易日及14:15
   主要預定時間執行`report automation-watchdog`；14:18只允許缺Start Ledger時
   取得一次重試，再建立`night-pre-session`啟動Ledger並驗證Context、Protocol、Engine Fingerprint、
   Investment Mandate、Risk、Paper Broker、Model Routing、AI Cost、Strategy Library、
   State、Config及Qualification的SHA-256。逾時時本輪只能cash。
2. 以`memory index`與具14:15以前截止時間的`memory recall`提供歷史異常；Memory不得改變當日規則。
3. 先用`market contracts`取得明確近月與次近月，再以`market session-evidence`
   取得同交易日完整日盤：每個契約必須恰有300根08:46至13:45的一分鐘K棒、
   時間正規化唯一、契約月份相鄰、SHA-256完整、唯讀且`order_effect: none`。
   Session Evidence最多三次短間隔相依資料重試；這是同一Transaction內的資料重試，
   不得冒充14:18缺Start Ledger重試。耗盡後本輪現金並告警。
4. 以該Session Evidence執行Market Summary／Indicators並建立
   `Bull／Bear／Sideway × High／Normal／Low` Regime。日盤未完整、資料衝突或
   Regime不確定即現金。
5. 只對`tmf-day-price-shock-night-reversal 0.1.0`執行
   `strategy evaluate --purpose paper --session-evidence <artifact>`；Signal必須聲明
   同交易日夜盤15:00至05:00、同一明確契約、未讀取未來價格，且
   `target_position_after_night_close`、`target_position_during_closed_interval`、
   `target_position_during_next_day_session`及`target_position_after_next_day_close`皆為零。
   營運Session Evidence不得用於Research或歷史Backtest。
6. Portfolio Agent依Signal與Regime決定現金或最多一口TMF計畫。不得因歷史空方弱勢臨時刪除空方規則，也不得事後挑參數。
7. 若Signal為現金，封存Portfolio cash決策與Impact Scan，夜盤連續曝險Monitor維持暫停；
   仍保留15:00以及04:45／04:50／04:55／05:00固定安全閘門。
8. 若Signal非現金，只封存待15:00重新定價的Portfolio意圖；不在夜盤開始前建立Risk Authorization或假設成交。
9. 產生盤前Run、Handoff、Report與AI Cost Observation，並使用該Run建立
   `night-pre-session` terminal Ledger。正常結果不寄Email；異常依Report Outbox與
   Gmail回執流程處理。

## Fail-closed

Context混用、日盤K棒不完整或時間映射不唯一、資料來源衝突、夜盤Summary被誤當已完成、
策略資格、Engine Fingerprint或雜湊不符、Signal契約或05:00後目標部位不明、模型路由錯誤時停止，不建立新風險。
