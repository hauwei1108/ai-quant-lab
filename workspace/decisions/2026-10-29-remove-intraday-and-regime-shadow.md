---
decision_schema_version: 1
decision_id: paper-remove-intraday-and-regime-shadow-20261029
date: 2026-10-29
owner: Repository Owner
status: approved_for_implementation_disabled_until_release
decision_source: On 2026-10-29 the Owner merged the plan workspace/plans/2026-10-29-remove-leftover-paper-steps.md (§4.3 to §4.6), after answering "刪" to removing the leftover steps of the Paper trading day; it takes effect with the next Paper Release.
authority_effect: removes_paper_steps_only
investment_decision: false
risk_approval: false
execution_authorization: false
live_effect: none
---

# 拿掉 11:00 盤中決策與 regime 影子服務

## 情境

每個策略自己在 08:15 依凍結規則算 Regime 與訊號，各自 1 口、各自記帳停損（`workspace/plans/2026-10-29-independent-strategy-portfolio.md`）。之後還留著幾個不影響下單的步驟：

- 11:00 的盤中 worker 會再抓一次資料、開一個容器，但它只會輸出 `hold`，沒有任何下單路徑讀它。
- 08:15 成功後另外啟動的 `aiql-agent-paper-regime-shadow`，用同一份固定規則把盤勢再算一次。接收端在接受前本來就用這份規則重算核對。
- `select-strategy` 還能把某天縮小到單一策略，或交回整份名單。
- 單日試跑已退役，Risk 卻還留著它的 6000 元例外（issue #183）。

## 決定

- 日計畫改為 `paper-day-plan-4.0.0.yaml`：`selection_mode: independent_strategies`，08:15 的階段叫 `signal`，沒有 `intraday_decision`。
- 刪除 11:00 盤中決策的 worker、資料擷取、接收與演練路徑。刪除 `aiql-agent-paper-regime-shadow` 服務與它的派送、Runtime 指令、SQLite 寫入與發布證據。
- 08:15 的 worker 改名為 `aiql-agent-paper-signal`（控制動作 `decide-signal`）。舊的 `aiql-agent-paper-decision-premarket`、`-decision-intraday`、`-regime-shadow` 在安裝新控制包時停用並移除。
- 舊名字仍會出現在既有的 SQLite 證據裡，所以程式裡有幾個名字照舊：phase `premarket`、事件 `premarket_decision_accepted`、inbox `premarket.json`、通知元件 `premarket`、驗證群組 `premarket_input`。Dashboard 照樣讀得到舊日子的盤中建議與 regime 稽核紀錄，新日子不會再有。
- `select-strategy` 只接受「指定日 cash」。指定單一策略與 `ai` 模式一律拒絕。
- Risk 刪除試跑的 6000 元例外。每筆仍適用同一個 4000 元上限。
- 進場紀錄的 `operation.agent_decision_times` 改為 `signal_time: "08:15"`。
- 每日 Context 的欄位名不改。`context_id` 仍是 `paper-daily-selection`；`maximum_total_contracts` 與 `maximum_planned_loss_twd` 是每個策略的上限（1 口、4000 元），帳戶合計上限在 Portfolio Policy。這些已寫進程式註解、`docs/operations/paper-host.md` 與 `CONTEXT.md`。

## 不變

進場、停損、平倉、對帳、Risk 上限、Broker 路徑與夜盤都不變。每日緊急 EOD 安全路徑也保留它讀舊盤中決策檔的旗標：升級或回退時，控制包和 Runtime 版本可能暫時不一致，安全路徑不能因此失敗。Paper only，Live 關閉。

## 回退

另立 Decision，從 Git 歷史恢復 3.0.0 日計畫與被刪的路徑，再發一次 Release。
