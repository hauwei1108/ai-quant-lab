---
decision_schema_version: 1
decision_id: external-engineering-skills-reference-20260803
created_at: "2026-08-03T00:04:34+08:00"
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
supersedes:
  path: workspace/decisions/2026-08-02-external-engineering-skills-reference.md
  sha256: c00f9dbf11dde405c1fef8c9e8d3ed5674d37afe69075e2b5e4fcfef7577fe51
---

# 完整引用 Matt Pocock 工程 Skills

## 決定

依使用者要求，補齊圖片中的上游工程 Skills。`code-review` 已於前一版引用，本次新增：

- `grill-me`
- `to-spec`
- `to-tickets`
- `implement`
- `writing-great-skills`
- `improve-codebase-architecture`

加上既有的 `tdd`、`diagnosing-bugs`、`code-review`、`codebase-design`、`domain-modeling`，圖片中的七個 Skill 全部存在於 `.agents/skills/`。

來源固定於 `mattpocock/skills` commit `2ab958093e83e0ec752e6c1c5932da465bf23e0c`；每個 `SKILL.md` 的 SHA-256 與適配規則記錄於 `.agents/skills/README.md`。

## 不變邊界

這是工程品質、需求對齊、架構思考與 Skill 編寫能力的補強，不是投資、風控、券商、Paper、Live 或 Automation 權限變更。AI Quant Lab 的 `AGENTS.md`、`rules/`、既有投資 `skills/`、`workflows/`、Context、角色權限與 Release Gate 優先。

上游要求的 issue tracker、根目錄 `CONTEXT.md` 或 `docs/adr/` 不得自行啟用；使用時必須映射到本專案既有的 Context、Decision、Handoff、Workflow 與報告位置。

## 影響掃描

固定點影響掃描：`workspace/decision-impact-scans/external-engineering-skills-reference-20260803.yaml`，
SHA-256 `613781885d02c425a032f832e5928e2a52253d7eecfe96363cdd60b6ce2a0e2a`。

固定點後的全域 `report audit --cycle 2026-08-03` 產生
`reports/audit/2026-08-03/audit-ec4855fe8e11.json`（SHA-256
`55d7ec980fec8a65405fe743f0699310d47aa9d96fad30c0648f71e478139c47`）。Audit 的 124 個失敗是既有
RC8 JSON／legacy integrity 基線缺口，未命中本決定新增的檔案；本決定不宣稱全域 Audit 通過，也不把
該既有缺口擴大成外部 Skills 的修復範圍。第二次影響重掃確認本決定的未處理影響為零。

## 來源與授權

來源：[mattpocock/skills](https://github.com/mattpocock/skills)，授權為 MIT；完整授權文字保留於 `.agents/skills/LICENSE-mattpocock-skills.txt`。
