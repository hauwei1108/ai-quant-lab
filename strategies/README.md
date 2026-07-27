# Strategy Library

本目錄保存已版本化的正式策略，不保存臨時研究程式。

每個策略使用獨立目錄：

```text
strategies/<strategy-id>/
  STRATEGY.md
  versions/
  evidence/
```

Candidate 在 `workspace/candidates/` 中成長；通過規定生命週期後，才由 Strategy CLI 登錄到此處。

策略定義必須包含：

- 可否證假設
- 適用與不適用市場
- 完整交易規則
- 參數邊界
- 資料與成本假設
- 風險及失效條件
- 版本與證據索引

未通過回測、獨立驗證及 Paper Trading 的策略不得進入 Live。
