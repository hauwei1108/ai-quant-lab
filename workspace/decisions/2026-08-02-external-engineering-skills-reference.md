---
decision_schema_version: 1
decision_id: external-engineering-skills-reference-20260802
created_at: "2026-08-02T23:57:39+08:00"
owner: AI Quant Lab Agent（平台開發模式）
status: approved
impact_scan_status: completed
unresolved_items: 0
authority_effect: none
investment_decision: false
risk_approval: false
execution_authorization: false
paper_expansion_permitted: false
live_effect: none
---

# 引用 Matt Pocock 工程 Skills

## 決定

選擇性引用 `mattpocock/skills` 的五個工程 Skills，固定於來源 commit
`2ab958093e83e0ec752e6c1c5932da465bf23e0c`，落在 `.agents/skills/`：

- `tdd`
- `diagnosing-bugs`
- `code-review`
- `codebase-design`
- `domain-modeling`

這些檔案是 repository-owned copy；更新必須人工重新審查、重新固定來源 commit、重算 SHA-256，且不能背景自動更新。

## 不變邊界

這是工程品質與共享語言的補強，不是投資、風控、券商、Paper、Live 或 Automation 權限變更。AI Quant Lab 的 `AGENTS.md`、`rules/`、既有投資 `skills/`、`workflows/`、Context、角色權限與 Release Gate 優先；本決定不改市場、商品、Session、資金、策略、排程、資料來源或完成標準。

## 影響掃描

固定點影響掃描：`workspace/decision-impact-scans/external-engineering-skills-reference-20260802.yaml`，
SHA-256 `618cb5ef92b877fd1ce0fc1e639e8b45ac937401006b50a14a8213ffd4725f4c`。

固定點後的全域 `report audit --cycle 2026-08-02` 產生
`reports/audit/2026-08-02/audit-ec4855fe8e11.json`（SHA-256
`3391e366201ddf0cf389da4a02dc06e8c63af98aec2426cda2840d8e04874760`）。Audit 的 124 個失敗是既有
RC8 JSON／legacy integrity 基線缺口，未命中本決定新增的檔案；本決定不宣稱全域 Audit 通過，也不把
該既有缺口擴大成外部 Skills 的修復範圍。第二次影響重掃確認本決定的未處理影響為零。

## 來源與授權

來源：[mattpocock/skills](https://github.com/mattpocock/skills)，授權為 MIT；完整授權文字保留於 `.agents/skills/LICENSE-mattpocock-skills.txt`。
