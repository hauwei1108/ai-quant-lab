---
gap_id: multi-automation-operational-qa-plan
created_at: 2026-08-15T20:03:00+08:00
reported_by: independent-operational-qa
workflow: tmf-foreign-positioning-agent-paper-canary-20260815-rc1
step: freeze_pre_execution_operational_qa_plan
status: open
---

# 缺少的 Tool 能力

## 需要的 CLI 契約

`report operational-qa-plan` 與 `ops release verify|freeze` 必須能對同一個 Release 精確綁定並驗證多個正式 Codex Automation Definition、Prompt、Registry entry、Candidate Bundle entry 與各自的同身分 Runtime Smoke。

目前 schema 1 只接受單一 `automation_definition`，正式 Runtime Smoke 也只允許一個固定 `formal-control-plane-same-identity-runtime-smoke` 情境；但本 Release 的控制面同時包含 `ai-quant-lab-paper-premarket` 與 `ai-quant-lab-paper-intraday`。

## 為何阻塞

若只選其中一個 Definition，另一個會產生 Paper 決策的正式 Automation 沒有被 Frozen Plan 或正式 Runtime Smoke 涵蓋，無法證明完整 Release 身分、工作目錄、Sandbox、Retry 與零交易權限。

RC1 目前另有可重現的前置失敗：

```text
python tools/ops/bin/ops.py release verify --release-id tmf-foreign-positioning-agent-paper-canary-20260815-rc1
release_semantic_cross_binding_invalid (required_release_bindings)
Release缺少Definition、Prompt、Contract、Registry、Candidate Bundle或必要Ops／Report Tool Binding
```

Manifest 也未包含現行 QA Plan schema 強制要求且必須屬於同一 Release 的 `model_policy` 與 `cost_policy` Binding，因此 `report operational-qa-plan` 不能合法產生 Frozen Plan Artifact。

## 不可採用的繞過方式

- 不得只驗收盤前 Automation，卻宣稱盤中 Automation 已驗證。
- 不得把互動式 Shell、Repository 單元測試或 PAUSED Definition 當成正式 Runtime Smoke。
- 不得手工製造 Frozen Plan JSON、Runtime Receipt 或 Automation 控制面 Evidence。
- 不得在正式 Automation handler 不可用時以 TOML、Definition 或文字聲明冒充已建立的排程。

## 建議建立順序

1. 先讓 Release schema 能表示兩個 Codex Automation 的完整必要 Binding，或把它們拆成具有明確相依關係、各自可獨立 QA 的 Release。
2. 補齊同 Release 的 Model Policy、Cost Policy、Ops Tool 與 Report Tool Binding。
3. 讓 Frozen QA Plan 可以對每個正式 Automation 各有唯一同身分 Runtime Smoke 與啟用前後 PAUSED 證據。
4. 重新建立 draft RC，通過 `ops release verify` 後，才由獨立 QA 凍結事前 Plan 並開始測試。

## RC3 暫時處理

RC3 以單一零交易 QA Runtime Definition 加上不可分割的 Candidate Bundle、Registry composite gate 與 Release Manifest 雜湊，已可合法凍結事前 QA Plan。Frozen Plan 另把盤前、盤中與 AWS Runtime 各自列為 required scenario，並明定 QA Runtime Smoke 單獨通過不得放行。

本缺口仍維持 open：現行 `ops release verify` 的 schema 1 Semantic Gate 只會硬驗 Candidate Bundle 中的 QA Runtime entry，不會逐筆硬驗兩個 business candidate entry 或 composite gate。Canary 前仍必須由獨立 QA 逐一取得兩個正式 Automation 與 AWS Runtime 的原生證據；任一缺少或不明都必須維持 `unknown / paused_failed_closed`。
