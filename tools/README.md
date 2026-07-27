# Tools 與 CLI

每個 Tool 是獨立 CLI，供所有 Agent 框架共同使用：

- `market`
- `strategy`
- `backtest`
- `portfolio`
- `risk`
- `broker`
- `report`

CLI 只提供確定性能力，不替 Agent 做投資決策。共同輸出與錯誤規格見 `common/CLI_PROTOCOL.md`。

`REGISTRY.yaml` 是唯一能力狀態來源。`contract_defined` 只代表介面已建立，不代表命令可以執行。
