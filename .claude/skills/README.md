# 外部工程 Skills：Matt Pocock

本目錄是 AI Quant Lab 對 [mattpocock/skills](https://github.com/mattpocock/skills) 的版本化、選擇性引用。

## 來源

- Repository：`https://github.com/mattpocock/skills`
- 固定 ref：`main`
- 來源 commit：`2ab958093e83e0ec752e6c1c5932da465bf23e0c`
- 授權：MIT，詳見 `LICENSE-mattpocock-skills.txt`
- 更新方式：手動重新審查、重新安裝並更新本檔；不接受背景自動更新

## 已引用

- `tdd`：以 public interface 與已確認 seam 驅動 red-green-refactor
- `diagnosing-bugs`：建立可重現、可判定的診斷迴圈，再進行假設、修復與回歸驗證
- `code-review`：將 Standards 與 Spec 兩條審查軸分開
- `codebase-design`：以 module、interface、seam、adapter、depth、locality 建立共享設計語言
- `domain-modeling`：在術語與架構決策形成時主動釐清並留下可追溯記錄
- `grill-me`：針對計畫或設計進行使用者主導的需求釐清
- `to-spec`：將已對齊的對話整理成可追溯規格
- `to-tickets`：把規格拆成具有阻塞關係的 tracer-bullet tickets
- `implement`：依規格與 tickets 實作，結合 TDD 與 code review
- `writing-great-skills`：編寫與審查可預期、可組合的 Agent Skills
- `improve-codebase-architecture`：以報告與對話找出架構深化機會

## AI Quant Lab 適配規則

1. `AGENTS.md`、`rules/`、本專案 `skills/`、`workflows/`、`workspace/context/` 與角色權限優先於本目錄內容。
2. 這些 skills 只補強平台工程品質；不得賦予投資判斷、風控、券商、Paper／Live 或 Automation 權限。
3. 投資作業仍須先遵循 `skills/run-investment-team/SKILL.md`；不能以 TDD、除錯或 code review 流程繞過 CLI、Risk Tool、Broker Tool、Release Gate 或 fail-closed 條件。
4. `domain-modeling` 的術語與決策記錄應落在既有 `workspace/context/`、`workspace/decisions/` 與相關治理文件，不得未經授權新增或取代根目錄 `CONTEXT.md`／`docs/adr/` 拓撲。
5. `code-review` 的 fixed point、Spec 與 Standards 必須以本 Repository 的 commit、Context、Rules、Workflow 與 artifact 為準；不存在的 issue tracker 設定不可自行推定。
6. `diagnosing-bugs` 的測試、trace、fixture 或 instrumentation 必須遵循本專案的秘密、外部介面與版本控制規則；投資作業不得直接呼叫第三方 API 或臨時繞過正式 CLI。
7. `grill-me`、`to-spec`、`to-tickets`、`implement` 與 `improve-codebase-architecture` 若要求 issue tracker、`CONTEXT.md`、`docs/adr/` 或其他上游拓撲，必須映射到本專案既有的 Context、Decision、Handoff、Workflow 與報告位置；不得自行執行上游 setup 或擴張範圍。
8. `writing-great-skills` 只能改善 Skill 的可預期性與可組合性；不得修改本專案的安全、權限、風控、Broker、Paper／Live 或 Release Gate 語意。

## 完整性

本目錄下的上游檔案是可編輯的 repository-owned copy；任何修改都必須重新審查上游差異、更新來源 commit 與雜湊證據，並依本專案版本控制規則提交。

## SHA-256

以下雜湊對應來源 commit 的 `SKILL.md`：

```text
a8d50abac5a4018f60e1d911d4b6f4e36454ca14d6c390c0695a578c7de65dad  codebase-design/SKILL.md
6a65cc61114f96db07ec41e3920e67c9c5bf70dd6e0901eb9460ebcb2bdc209f  code-review/SKILL.md
7a0779480f323a66d109404646bcc1a14bf0232b45b3e3ea93b652a035718acb  diagnosing-bugs/SKILL.md
152e2c97239affb12a60c5f4a7e74ab546a49ae169688c81f4e2ccc42dafa579  domain-modeling/SKILL.md
6189dfceb7304a6e5558f75d87e68fa3bc7fcf7ba120e44f21f8a61fe01eba54  grill-me/SKILL.md
6d3fd9e83b8f36e5213854779db49b256a457a7ebb4a503e53fa7dcff696adc3  implement/SKILL.md
4b4cb798c3863d5b6f5c0b4604af1ecb5beb6df82553c972898a91ba38bcf289  improve-codebase-architecture/SKILL.md
5363bb2775679fe9311fbb67947f95359169c6e7f1fac77c0f25e190bca6cf2f  tdd/SKILL.md
267638edd513b5918de626ad5605d261952abb7428cb308869c663ca924e93e7  to-spec/SKILL.md
5ecdf1d4df8a360ed39df21a2347f97ba177afd449a577da4f6b6ea8e1ebb808  to-tickets/SKILL.md
4d6ccbc3760b1bd4107c495a79872286ea69494003f3b0a719fc95b147457061  writing-great-skills/SKILL.md
```
