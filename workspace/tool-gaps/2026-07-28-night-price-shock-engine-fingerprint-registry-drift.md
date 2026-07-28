---
gap_id: night-price-shock-engine-fingerprint-registry-drift-20260728
created_at: 2026-07-28T08:58:00+08:00
reported_by: Governance Review Agent
workflow: workflows/governance/decision-impact-scan.md
step: 前瞻Paper Signal日期契約修復的策略行為指紋不變驗證
status: resolved_by_immutable_revalidation
severity: resolved
---

# 夜盤 Price Shock Engine 指紋登錄值與目前實作不一致

## 發現

- `backtest fingerprint --engine tx-day-price-shock-night-reversal`目前重算值為`9b6f2bff6bb923c7b56d0b21eb7b58853ae17e0bccd0e28374831ce346f756d3`。
- `tools/REGISTRY.yaml`、夜盤Qualification與Observation Protocol仍綁定`58be76e22dde77e9e4cfd82b20180fc38fd898532c1d47e6bd59974ee80bb204`。
- 直接使用本次修正前的Git `HEAD`來源重算，結果同樣是`9b6f2bff6bb923c7b56d0b21eb7b58853ae17e0bccd0e28374831ce346f756d3`；因此此漂移不是本次前瞻日期契約修正造成。
- `tx-directional-carry`與`tx-day-price-shock-cross-session-reversal`的修正前後指紋均維持其既有登錄值。

## 影響

- 本缺口不影響2026-07-28日盤兩個策略的前瞻Signal日期契約修復；兩者沒有使用此夜盤Engine。
- 在重新驗證差異、建立新Qualification／Protocol版本並完成固定點前，舊夜盤Price Shock策略不得僅憑舊指紋取得新增風險。
- 不得覆寫歷史Qualification、Protocol或既有Observation。

## 建議處置

1. 比對`4d297b1`建立夜盤Engine後與`3358f02`跨Session Engine加入後的共享實作元件差異。
2. 證明夜盤行為未變時，建立新版本Qualification與Protocol綁定目前指紋；若行為有變，先重跑完整Backtest與Validation。
3. 更新Tool Registry並執行相關測試、Audit與決策影響固定點重掃。

## 2026-07-28重新驗證結果

- 現行Engine 1.20.1以原Config重跑基準、加嚴成本、shock90、reference63與range125，共五個情境。
- 全部績效、逐日狀態、完整往返、交易與完整性結果均重現。
- 唯一差異是修正舊版錯置的日盤警告文字；不影響訊號、部位或損益。
- 新版Qualification：`workspace/validation/experimental-paper/tmf-day-price-shock-night-reversal-0.1.0-engine-1.20.1.yaml`。
- 新版Protocol：`workspace/observations/protocols/tmf-night-price-shock-experimental-paper-v2.yaml`。
- 本Engine指紋漂移缺口已解決；Automation綁定傳播另由獨立Tool Gap管理。
