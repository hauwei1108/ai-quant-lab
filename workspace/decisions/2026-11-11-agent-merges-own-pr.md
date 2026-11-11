---
decision_schema_version: 1
decision_id: agent-merges-own-pr-20261111
date: 2026-11-11
owner: Repository Owner
status: approved
decision_source: On 2026-11-11 16:55 Taipei the Owner wrote in the project chat "PR也不用給我過了 有留下紀錄就好", and at 16:57 chose "照開 PR，我自己合併" on the decision card asking how trading-related changes should keep a record. At 16:53 the Owner also wrote "不要再用Ci 有問題 你在session看就好了".
authority_effect: no_change_to_paper_or_live_authority
investment_decision: false
risk_approval: false
execution_authorization: false
live_effect: none
---

# 走 PR 的變更由 Agent 自己合併，PR 只作為紀錄

## Owner 決定（2026-11-11）

1. `.claude/rules/git-flow.md`「一定走 PR」的變更照舊開 PR，但不再等 Owner 審核合併；Agent 在測試與適用的 `safety-reviewer` 通過後自己合併，並在對話用一行告訴 Owner 改了什麼。
2. PR 是紀錄：說明要寫清楚目標、修改、測試結果、安全檢查結論與未觀察的層。
3. 測試與檢查在 Agent 的 session 內跑並直接看結果，不等、不盯 GitHub Actions。

## 明確不包含

- 換版、`replay-entry`、停 Paper 仍要 Owner 對該次動作的同意；解 Recovery Gate 要 Owner 當下同意。
- Paper／Live 權限、資金與 Risk 上限、Broker、排程等 `rules/decision-change-control.md` 所列項目仍是 Owner 決定；合併 PR 不等於核准這些項目。
- Live 相關工作與 Go Paper 首次接手仍需 session 以外的獨立審查。
- 不讀秘密、不碰 Live、Risk 拒絕不覆寫等 `CLAUDE.md`「交易安全」各項不變。
- GitHub Actions workflow 本身沒有停用或刪除；是否要關掉 CI 未決定。

## Rollback

Owner 說一句即可恢復「Owner 合併＝核准」；刪掉 `git-flow.md` 做法第 6 點並把本檔 `status` 改為 `superseded`。
