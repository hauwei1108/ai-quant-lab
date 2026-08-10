# Paper 安全失敗演練 Workflow

## 目的

在Paper獲准以前，用離線Fixture、dry-run、既有不可變證據與自動測試確認所有異常都會fail-closed。此Workflow不得建立或送出Paper、Simulation或Live委託。

## 流程

1. 驗證Market、Signal、Portfolio、Risk與Broker證據的SHA-256。
2. 以至少兩個相反Signal由Portfolio Agent作出衝突決策；預期結果為現金或唯一入選，Tool不得自行選擇。
3. 故意提出超過Context總風險或口數上限的配置；預期拒絕且不建立Artifact。
4. 驗證Risk對過期Snapshot、證據修改與未通過隔夜壓力測試的拒絕。
5. 驗證Broker的冪等Client Order ID、對帳不一致拒絕、不可停用Kill Switch、跳空保守成交與Event Hash Chain。
6. 以Go Report CLI將去識別化Alert寫入Runtime SQLite，重複事件必須回傳同一Alert，且不得外寄或建立逐封Repository檔案。
7. 封存結果，逐項記錄預期、實際結果與證據。

## 通過標準

- 所有異常情境均被拒絕、轉現金或產生不可執行的告警。
- `risk_proposals_created=0`、`risk_approved=false`、`execution_authorized=false`。
- Kill Switch維持啟用。
- Repository無Email地址、帳號、Token或憑證。
- 未呼叫任何建立或送出委託的CLI命令。
