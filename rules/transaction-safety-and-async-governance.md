# 交易安全與非同步治理邊界

## 交易安全主線

交易安全主線只包含當下完成委託、部位、保護停損、取消、強制歸零、Snapshot、
Reconcile及其不可變Terminal所需的工作。

Memory、Research、Repository Audit、AI Cost、Email、Review、Live Readiness與Git均屬
非同步治理，不得延遲、阻止或改寫已完成的交易安全Terminal。

## 失敗處理

- 交易或當次必要證據失敗可阻止下一次新增風險或Release推進；AI Cost超標只通知，全Repository維護狀態不阻止工作。任何非同步工作都不得阻止取消、停損、Risk Exit或歸零。
- Broker狀態不明時先Status與Reconcile；不得盲目重送。
- Runtime、Control Plane、Dependency或Evidence不明時只能`unknown`或`failed_closed`。
- 任何失敗不得擴大資金、Risk、Broker、Paper或Live權限。

## SQLite與Outbox

- Runtime mutation與Artifact／Alert Outbox必須在同一SQLite Transaction提交。
- Outbox寫入Repository採冪等鍵；成功後保存路徑、SHA-256與匯出時間。
- 資料庫不得保存秘密、原始帳號、原始收件地址或券商憑證。
- 資料庫檔、WAL及SHM不得提交Git；Migration、Schema、CLI與不可變匯出Evidence必須提交。

## 完成宣告

`transaction_safe`只表示交易安全終態已封存；`governance_pending`仍可存在。
只有全部required Schedule與治理Gate完成，Cycle才可`completed`。此狀態仍不得冒充
策略驗證、Runtime Canary或Live Readiness。
