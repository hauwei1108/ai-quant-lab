---
gap_id: market-data-sync-immutable-partition-contract-mismatch-20260730
created_at: 2026-07-30T17:47:55+08:00
reported_by: Review Agent
workflow: tools/market data sync
step: 相同商品與日期範圍再次同步
status: open_blocking_same_range_resync
severity: high
---

# Tool Gap：Market Data Sync 實作違反不可變分區契約

- Gap ID：`market-data-sync-immutable-partition-contract-mismatch-20260730`
- 狀態：`open_blocking_same_range_resync`
- 發現日期：2026-07-30
- 影響 Tool：`market data sync`
- 影響範圍：相同商品與日期範圍的再次同步

## 缺少的 CLI 契約

Market CLI 每次取得資料時，都必須：

- 建立唯一版本、內容定址或帶取得時間的不可變 Snapshot。
- 不覆寫既有 JSONL 分區與 Manifest。
- 提供可驗證的「目前最新版本」Selector 或 Index。
- 保存資料內容、Manifest、來源、取得時間與父版本雜湊。
- 明確定義相同內容的冪等結果及不同內容的衝突處理。
- 提供同範圍重抓、晚到資料、資料修訂與中斷寫入測試。

## 為何阻擋

`tools/market/CLI.md` 規定每次同步都產生不可變 JSONL 分區與 Manifest；但 `tools/market/bin/market.py` 的現行流程會把暫存檔 `replace` 到固定資料路徑，並以 `write_text` 寫入固定 Manifest 路徑。若在 FinMind 晚到資料出現後重跑同一日期範圍，既有盤前 Evidence 可能被覆寫，無法重建 Agent 當時看見的資料。

因此，在契約修正前，不得用「稍後再同步同一日期」處理 2026-07-30 的夜盤盤前資料缺口。

## 已驗證 Evidence

- 契約：`tools/market/CLI.md`
- 實作：`tools/market/bin/market.py`
- 受影響 Artifact：`workspace/data/market/finmind/TaiwanFuturesDaily/TMF/2026-07-30_2026-07-30.manifest.json`
- 當次 Manifest SHA-256：`2c278c3578422e8c98209c15a747c076d1e2ebd2e02512bb72df862f751f3971`

## 禁止替代作法

- 不得直接重跑相同日期範圍並接受覆寫。
- 不得刪除或改名既有分區來騰出固定路徑。
- 不得在投資 Workflow 直接呼叫 FinMind API。
- 不得使用臨時 Shell 搬移檔案冒充版本控制。
- 不得以最新資料回寫歷史 Ledger 或決策 Artifact。

## 建議處理順序

1. 更新 Market CLI 契約，定義版本化 Snapshot 與 Selector。
2. 先補齊不可變性、冪等與資料修訂測試。
3. 修改實作並搬移任何「最新版本」概念到獨立 Index。
4. 重新計算受影響雜湊，執行決策影響重掃、相關測試與 Audit。
5. 通過 Operational Preflight 後才允許 Automation 使用同範圍再次同步。
