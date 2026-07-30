---
gap_id: tmf-day-intraday-shadow-runtime-20260730
created_at: 2026-07-30T09:53:22+08:00
reported_by: Orchestrator
workflow: workflows/research/shadow-observation.md
step: 新增TMF日盤盤中Shadow觀察排程
status: open_blocking_shadow_automation
severity: high
---

# TMF 日盤盤中 Shadow Runtime 與 Engine Fingerprint 缺口

## 缺少的能力

現有Shadow Observation只支援週五盤後以完整交易日資料進行批次前瞻觀察。需要新增可稽核的
日盤盤中Shadow Runtime契約，至少定義：

- 專屬版本化Shadow Context，不得重用或切換活動Paper Context；
- 兩個既有TMF prior-day intraday策略的Engine Fingerprint與凍結Protocol；
- 明確行情採樣時點、同一明確契約、資料新鮮度、假設進出／評價規則及不可變Artifact；
- 無資料、過期報價、契約不符、排程重複與Runtime中斷時的fail-closed行為；
- 獨立Automation、Registry、Model Route、AI Cost外部呼叫上限、離線Preflight與Runtime證據。

## 為何阻塞

`workflows/research/shadow-observation.md`明定預設為週五盤後批次，且`backtest fingerprint`
目前未支援這兩個TMF prior-day intraday Engine。直接以Paper盤中曝險監控取代，會混用Context並
可能進入Market／Risk／Broker路徑，違反Shadow與Paper隔離規則。

## 不可採用的繞過方式

- 不得建立沒有版本化Runtime契約的Cron／Automation。
- 不得用Paper Context、Paper曝險監控或Paper快照冒充Shadow證據。
- 不得呼叫Portfolio、Risk、Broker或建立假Paper委託。
- 不得用日盤Shadow資料宣稱夜盤或跨午夜Coverage已完成。

## 建議修復順序

1. 基金經理人確認日盤採樣時點、行情呼叫上限與Shadow目標（訊號快照或假設進出）。
2. 進入平台開發，先定義CLI契約與不變Artifact Schema，再實作Engine Fingerprint及確定性測試。
3. 建立獨立Shadow Context、Protocol、Automation、Cost／Model政策綁定與離線Preflight。
4. 執行三個完整日盤Runtime週期；其結果只屬研究證據，不能升級Paper或Live。
