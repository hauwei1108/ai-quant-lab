---
decision_schema_version: 1
decision_id: paper-retire-single-day-trial-and-codex-20261029
date: 2026-10-29
owner: Repository Owner
status: approved_for_implementation_disabled_until_release
decision_source: On 2026-10-29 the Owner chose "試跑一起退役(建議)" on the project-thread card "刪掉 Codex 時，「單日試跑(Trial)」要一起退役嗎？"; it implements §4.5 of the approved plan workspace/plans/2026-10-29-independent-strategy-portfolio.md and takes effect with the next Paper Release.
authority_effect: removes_paper_lanes_only
investment_decision: false
risk_approval: false
execution_authorization: false
live_effect: none
---

# 單日試跑與 Codex 一起退役

## 情境

新架構（`workspace/plans/2026-10-29-independent-strategy-portfolio.md`）由程式在 08:15 對每個合格策略算 Regime 與訊號，選擇器與 Codex／OpenAI 都要刪掉。單日試跑（qualified single-day Paper Trial）是 Codex 唯一剩下的用途：它用 Codex 判斷單一策略、單一交易日。

## 決定

單日試跑和 Codex 一起退役，不保留任何替代路徑。

- 刪除：試跑的 Context、Plan、Definition、Queue Contract、Risk Policy、Operating Scope、Prompt 與 Codex 結果 Schema；主機控制的 `switch-paper` 與 `trial-*` 動作；`ops paper-trial` 與 `ops paper-decision submit`；Runtime 的 Codex 工作者、OpenAI proxy、用量紀錄；容器映像中的 Codex。
- Runtime 只接受每日名單 Context；試跑 Context、固定單策略 Context 一律 fail closed。
- 決策容器不再讀取金鑰，也沒有網路（`--network none`）。
- 主機不再需要 `OPENAI_API_KEY`；新 Release 上線後 Owner 可以刪除主機上的這把金鑰並在 OpenAI 撤銷。
- 要試新策略，改為加入每日名單（`rules/experimental-paper-entry.md`、`rules/strategy-lifecycle.md`）。

## 不變

Risk、Broker、Execution、口數與損失上限都不變；Paper only，Live 關閉。舊主機若仍有啟用中的試跑 timer，暫停證明照樣把它們算進去，並在安裝新控制包時移除。

## 回退

另立 Decision 並恢復 Git 歷史中的試跑檔案，Release 一次。
