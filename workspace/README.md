# Agent 共享工作空間

這裡是投資團隊的共享記憶，不是程式暫存目錄。

- `context/`：從使用者任務建立的本次市場、模式、商品、策略、資金與限制
- `handoffs/`：Agent 之間的正式交接
- `decisions/`：等待批准或已批准的重大決策
- `candidates/`：策略生命週期
- `tool-gaps/`：尚未具備或不符合契約的 CLI 能力
- `runs/`：Workflow 執行紀錄
- `observations/`：凍結策略的前瞻研究觀察、固定 Config 與每日紀錄；不是 Paper Trading
- `memory/`：時間安全、來源雜湊綁定的記憶索引、召回紀錄與待驗證教訓
- `templates/`：標準工作產物格式
- `data/`：Market Tool 管理的市場資料
- `logs/`：Tool 稽核日誌

Context 是任務的一部分，不是環境設定。沒有本次 Context 時，Agent 不得自行假設模式、商品、限額或實盤權限。
