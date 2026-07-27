---
gap_id: broker-shioaji-futures-simulation-test-20260724
created_at: 2026-07-24T15:24:00+08:00
reported_by: Execution Agent
workflow: broker-futures-simulation-test
step: simulation-login-and-place-order
status: resolved
---

# 永豐期貨模擬測試缺少 Broker CLI 能力

## 已完成的安全預檢

- `broker health --context workspace/context/current-task.yaml`
- Tool Run ID：`d8b94a588a9a47818d530f6eef6709cf`
- Shioaji SDK：1.2.8，可用
- `SHIOAJI_API_KEY`、`SHIOAJI_SECRET_KEY`：可用
- 唯讀保護：啟用
- CA：未啟用
- 正式或模擬環境皆未登入，沒有委託

## 缺少的 Tool 能力

目前 Broker CLI 固定以 `simulation=False` 建立正式環境唯讀連線，且沒有 `orders`、`buy`、`sell`、`cancel` 或專用模擬測試命令，因此不能完成永豐要求的：

1. `simulation=True` 登入測試。
2. 期貨 `place_order` 下單測試。
3. 更新並確認模擬委託狀態。

## 需要的 CLI 契約

建議新增用途受限的命令，而不是直接開放通用交易：

```text
broker simulation-capabilities --context <task_context>
broker simulation-test-futures-order --context <task_context> --contract TXFR1 --quantity 1 [--dry-run]
broker simulation-test-status --context <task_context> --test-run <run_id>
```

強制安全條件：

- Context 的 `mode` 必須為 `simulation`。
- SDK 建構必須硬性指定 `simulation=True`，不得由環境變數或命令列切換為正式環境。
- 只接受期貨帳戶、固定一口、限價、ROD、Auto，且商品必須由模擬環境合約表取得。
- `--dry-run` 只驗證請求；正式執行模擬測試時需明確記錄 `simulation=true`。
- 輸出只保留不可逆帳戶參照、商品代碼、模擬委託狀態與稽核 ID，不輸出憑證或個資。
- 命令完成後立即登出；任何環境或帳戶不一致立即停止。
- 不得共用或啟用正式下單出口。

## 為何阻塞

永豐官方要求模擬測試同時包含 `login` 與 `place_order`。唯讀健康檢查不會被永豐記錄為完整期貨 API 測試，而現有 CLI 若繼續執行只會連到正式環境，違反本次 Context。

## 不可採用的繞過方式

- 不得直接執行臨時 Python 或呼叫 Shioaji SDK。
- 不得把正式環境 `accounts` 或 `capabilities` 當作模擬測試。
- 不得建立 `.env` 或增加憑證輸出。
- 不得先開放通用正式交易命令再靠人工小心操作。

## 人類批准後的建立順序

1. 進入平台開發模式，先固定上述 CLI 契約。
2. 實作 simulation-only 登入與期貨一口測試命令。
3. 以離線 Fake SDK 測試「永不使用 simulation=False」及秘密遮蔽。
4. 回到 Execution Agent，在永豐測試服務時間執行模擬登入及一口期貨下單測試。
5. 等待至少五分鐘後，再以另一次明確授權的正式唯讀 `broker accounts` 確認 `signed=true`。

## 解決結果

基金經理已批准平台擴充，並於 2026-07-24 完成：

- 新增 `broker simulation-capabilities`。
- 新增用途受限的 `broker simulation-test-futures-order`。
- 強制 `mode: simulation` 與 SDK `simulation=True`。
- 固定 TXFR1、一口、買進、參考價限價、ROD、Auto。
- 加入 `client_order_id` 本地稽核與禁止重送機制。
- 14 項 Broker 測試及全平台 56 項測試通過。
- 模擬登入 Run ID：`635422dfb88d4d9eb3f93af1e72defc6`。
- 模擬下單 Run ID：`2f367ea8e3cb4aeeb29df797ab356d58`。
- 永豐結果：`Submitted`、狀態碼 `00`。
- 稽核 SHA-256：`eeea57a2fe527db386ea9da79425a809e669821379fee0a10db40b35b1372b23`。
- 正式環境未存取，沒有正式委託。

本 Tool Gap 已解除；期貨帳戶 `signed` 狀態仍需等待永豐審核後另行唯讀確認。
