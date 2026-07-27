---
decision_id: version-control-auto-sync-20260727
created_at: 2026-07-27T20:26:59+08:00
owner: AI Hedge Fund Manager
status: approved
decision_type: repository_version_control_governance
impact_scan_status: completed
unresolved_items: 0
---

# Repository有變更即Commit與Push

## 人類決定

AI Hedge Fund Manager於2026-07-27指示：「加條規則，有change就要commit push」。

## 決定

每個會改變Repository的任務、Agent工作或Automation，在宣稱完成前必須：

- 辨識並限制本次任務的變更範圍。
- 完成與風險相稱的測試、格式驗證、機密掃描及必要Audit。
- 建立Git commit並push至已設定的遠端當前分支。
- 驗證本機`HEAD`、遠端追蹤分支與`git ls-remote`的分支SHA一致。

沒有實質變更時不得建立空commit。Push失敗時必須標示`pending_push`並回報原因，不得宣稱任務完整完成。

## 安全與並行邊界

- 不提交已知失敗或尚未完成的中間狀態。
- 不擅自混入、覆寫、reset或丟棄其他使用者、Agent或Automation的並行變更。
- 不提交`.env`、秘密、憑證、個人帳號或被忽略的機密與執行資料。
- 不使用force push繞過衝突、Review或分支保護。
- 緊急停損、取消委託、降低部位、Kill Switch及停止新風險優先執行；Git同步於安全動作後補做。
- 本決定不新增投資、風控、券商、通知或Live權限。

## 同步結果

- 新增`rules/version-control.md`。
- 新增`workflows/governance/version-control-sync.md`。
- 更新`AGENTS.md`、Rules索引與Workflows索引。
- Checkpoint明確不取代commit與push。
- 並行工作樹與push失敗採失敗關閉。

## 決策影響掃描

- 初次掃描：`workspace/decision-impact-scans/version-control-auto-sync-20260727-initial.yaml`
- 最終重掃：`workspace/decision-impact-scans/version-control-auto-sync-20260727-final.yaml`
- 測試：8個Tool測試套件共219項通過。
- 結構驗證：486個YAML與272個JSON解析零失敗。
- 機密掃描：零命中。
- Repository Audit：1,224項檢查、阻斷失敗0；保留4個既有非阻斷`legacy_pre_audit_integrity`缺口。
- 第二次掃描新增項目均已處理。
- 未處理項目：0。
