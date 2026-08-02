# CLI 共同協定

## 秘密

CLI 只允許讀取三個程序環境變數：

- `FINMIND_TOKEN`
- `SHIOAJI_API_KEY`
- `SHIOAJI_SECRET_KEY`

模式、商品、策略、風險與限額必須由 `--context`、命令參數或輸入 Artifact 提供。

## 共同選項

```text
--context <workspace/context/current-task.yaml>
--format json|text
--output <path>
--dry-run
```

Agent 呼叫時預設使用 `--format json`。文字格式只供人類閱讀。

## JSON 外殼

所有 Tool 的 top-level JSON 外殼由 `tools/common/cli_contract.py` 建立；各 Tool
只提供自己的 command、資料、Evidence、warnings 與錯誤轉譯，不再各自複製外殼欄位。

```json
{
  "schema_version": "1",
  "tool": "market",
  "command": "summary",
  "run_id": "唯一識別碼",
  "timestamp": "含時區時間",
  "status": "ok",
  "data": {},
  "evidence": [],
  "warnings": [],
  "error": null
}
```

Tool 呼叫另一個 CLI 時，使用 `tools/common/cli_execution.py` 的固定 UTF-8、無 shell
JSON execution seam；下游 exit code 與 envelope 仍由上層依自身 domain policy 判定。

## Exit Code

| Code | 意義 |
|---|---|
| 0 | 成功 |
| 2 | 輸入或 Context 無效 |
| 3 | 能力或必要秘密不可用 |
| 4 | 資料過期、不完整或驗證失敗 |
| 5 | Risk 拒絕 |
| 6 | 外部服務失敗 |
| 7 | 券商帳務或狀態不一致 |

## 副作用

- 唯讀命令不得修改 Workspace。
- 寫入命令必須回傳產物路徑與雜湊。
- 交易命令必須先支援 `--dry-run`，並要求唯一 `client_order_id`。
- stdout 不得包含秘密、個人帳號或原始憑證。
