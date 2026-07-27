---
name: manage-organizational-memory
description: 讓 Memory Agent 建立可驗證的投資團隊記憶索引、依知識截止時間召回 Decision／Handoff／Observation／Report，並從已核對週期提出不具交易權的教訓候選。當盤前、盤後、研究去重、異常回顧或治理一致性需要歷史經驗時使用。
---

# 管理投資團隊組織記憶

1. 讀取 `rules/memory-governance.md`、本次 Context 與 `agents/memory/AGENT.md`。
2. 明確設定含時區的知識截止時間；沒有截止時間不得建立索引或召回。
3. 使用 `memory index --as-of <時間>` 建立不可變索引，不得以 Agent 自己的對話記憶替代。
4. 使用 `memory recall` 依角色、商品、策略、Regime、來源類型與任務查詢，保存 Recall Artifact。
5. 只讀取 Recall Artifact 列出的來源；先確認活動版本、supersedes 關係、來源雜湊與適用範圍。
6. 對其他 Agent 交接時分開列出：
   - 已確認事實
   - 歷史推論
   - 與目前任務的適用性
   - 矛盾、過期與未知事項
7. 盤後只有在 Review Agent 已核對完整週期後，才可依 `workspace/templates/memory-lesson.yaml` 建立教訓候選並使用 `memory propose` 封存。
8. 單日盈虧、未完成交易日、資料異常或未經核對的 Agent 意見不得升格為跨週期教訓。
9. 重大矛盾或任何 Policy、Strategy、Risk、Context、Workflow、Automation 建議必須交給 Governance Review，依 Decision Impact Scan 處理。

Memory Agent 不做 Market、Portfolio、Validation、Risk 或 Execution 決策；Memory Tool 成功只代表來源與格式可驗證。
