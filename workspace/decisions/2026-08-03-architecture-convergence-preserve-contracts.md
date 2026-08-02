---
decision_schema_version: 1
decision_id: architecture-convergence-preserve-contracts-20260803
created_at: "2026-08-03T00:44:27+08:00"
owner: AI Quant Lab Agent（平台開發模式）
status: approved_pending_propagation
decision_type: platform_architecture_refactor
impact_scan_status: in_progress
unresolved_items: 2
authority_effect: none
investment_decision: false
risk_approval: false
execution_authorization: false
paper_expansion_permitted: false
live_effect: none
---

# 架構收斂保留外部 CLI 與 Evidence Contract

## 決定與人類授權

使用者已明確同意：以既有 CLI 與 evidence 行為作為外部測試 seam，保留外部 CLI／evidence contract，全面重整內部 implementation。重構採 expand–migrate–contract，完成所有 caller 遷移、測試與治理驗證後才刪除舊 implementation。

本決定涵蓋的外部 contract 包含 command invocation、JSON envelope、exit/error behavior、evidence schema meaning、SHA-256 binding、immutable lifecycle 與 fail-closed semantics。內部 module 名稱、檔案位置、helper implementation 與 adapter 實作可改變。

## 不變邊界

- 不改變市場、商品、required Session、持倉期間、Strategy qualification、資金、Risk、Broker、Paper、Live 或 Automation scope。
- Required Session 維持 day、night、cross_midnight；目前 intraday Context 只代表工作窗口，不縮小平台範圍。
- 不新增交易、Risk、Broker、Live 或 Paper 權限；Broker 仍是唯一券商出口，Risk 拒絕不可覆寫。
- 不改寫、覆蓋或刪除歷史 immutable evidence、QA decision、runtime receipt 或 RC artifact。
- 不建立或讀取 Repository `.env`，不輸出或提交秘密與個人帳號。
- 任何可進入 Automation、Paper 或 Live 的程式變更仍需 operational preflight、獨立 Operational QA、required Session E2E 與既有 Release Gate；本決定本身不啟用 Runtime。

## 實作方向

1. 以既有 CLI＋evidence seam 建立 characterization、contract 與 golden baseline。
2. 建立 deterministic artifact／provenance deep module，domain module 透過 adapter 接入。
3. 依序處理 report／ops evidence lifecycle、market source、broker session、strategy／backtest execution。
4. 只有在新舊外部語意等價且所有 caller 已遷移後，才移除舊 implementation。

正式 spec：`.scratch/architecture-convergence/spec.md`。9 張 tickets 的粒度與 blocking edges 已獲使用者確認，並已完成主要 implementation migration；目前進入 final governance verification，尚未宣稱 operational_ready。

## 影響掃描

- 規劃階段掃描：`workspace/decision-impact-scans/architecture-convergence-preserve-contracts-20260803-initial.yaml`
- 規劃階段固定掃描：`workspace/decision-impact-scans/architecture-convergence-preserve-contracts-20260803-final.yaml`
- implementation migration 初始掃描：`workspace/decision-impact-scans/architecture-convergence-preserve-contracts-20260803-migration-initial.yaml`
- 需要同步：共用 foundation、CLI envelope、source／session／execution adapter 已遷移；final scan 仍需綁定實際程式雜湊、完整回歸、Audit 與 release gate 結果。
- 不需修改及理由：active Context、Operating Scope、model/cost policy、Risk／Broker policy、CLI contract、Registry authority、Automation schedule 與 Paper／Live gate 的語意不變。
- 受影響雜湊與 Automation：目前沒有 active policy、Context、Automation 或 immutable operational artifact 被修改；實作階段若改 Tool／Contract／Registry，須重新計算相關 SHA-256 並建立新的 release evidence。
- 測試與 Audit：contract baseline、相關 CLI tests 與 E2E 已執行；final scan 前仍執行 YAML／JSON validation、secret scan、`report audit` 與必要 operational preflight，Operational QA 未通過前不得宣稱 operational_ready。
- implementation migration 第二次掃描結果：`workspace/decision-impact-scans/architecture-convergence-preserve-contracts-20260803-migration-final.yaml`；掃描確認離線遷移與 offline preflight 已完成，但全域 Audit 有既有完整性 failure，且本次未建立獨立 Operational QA，因此 Decision 仍維持 pending propagation。
- 目前未處理項目：2（既有全域 Audit failure；本次變更的獨立 Operational QA／formal runtime smoke 未執行）。

## 人類決定

使用者於 2026-08-03 明確同意採用上述外部 contract 保留與內部 implementation 全面收斂方向。
