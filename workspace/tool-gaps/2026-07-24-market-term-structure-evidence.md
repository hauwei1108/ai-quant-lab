---
tool_gap_id: market-term-structure-evidence-20260724
created_at: 2026-07-24T17:56:00+08:00
reported_by: Research Agent
task_id: research-tx-term-structure-carry-2026-07-24
status: resolved
severity: blocking
resolved_at: 2026-07-24T18:00:00+08:00
---

# Market CLI 缺少期限結構證據

## 研究需要

人類已批准以現有 FinMind 多契約日資料研究台指期期限結構／Carry。Research Agent 必須先取得：

- 指定交易日可用的非價差 TX 契約月份、價格、成交量與未平倉量。
- 依固定且可稽核規則選出的近月／次近月。
- 不含未來資料的近月對次近月價差、月份距離與每月正規化曲線斜率。
- 歷史期間的完整曲線可用率與資料品質警告。

## 現有能力

`market health`、`market data status`、`market summary` 與 `market indicators` 只提供主力價格／指標及 Regime 證據，不提供多契約期限結構。

2026-07-24 的 CLI 證據：

- Market Tool 狀態：`ok`。
- TX 資料：60,942 筆，2010-01-04 至 2026-07-23。
- `health.data.capabilities` 未包含 curve、term structure 或 carry。

## 邊界

Research Agent 不得直接讀 JSONL、匯入 Python 模組、呼叫 FinMind API／SDK 或以臨時腳本取代正式 CLI，因此研究在本步停止。

## 建議契約

新增只計算資料事實、不做策略判斷的命令：

```text
market curve --product TX --session day|night --date <date>
market curve-history --product TX --session day|night --start <date> --end <date>
```

輸出必須包含資料來源、Manifest／SHA-256 證據、選約規則、契約月份、價格欄位、成交量、未平倉量、月份距離、曲線價差、每月正規化斜率、缺漏／排除原因與品質警告。

CLI 不得輸出 long／short、策略、Regime、門檻或交易決策。

## 解決結果

已新增並驗證：

```text
market curve --product TX --session day|night [--date <date>]
market curve-history --product TX --session day|night --start <date> --end <date>
```

驗證證據：

- Market CLI 離線測試：12/12 通過。
- 實際資料垂直驗證：`health`、`curve`、`curve-history` Exit Code 均為 `0`。
- 2010-01-04 至 2026-07-23 日盤共有 4,056 個交易日，完整相鄰曲線 4,056 日，覆蓋率 100%。
- CLI 只回傳資料、選約規則、曲線計算與品質警告；未輸出策略或交易決策。
