---
decision_id: operational-semantic-and-night-safety-hardening-20260730
created_at: 2026-07-30T09:27:47+08:00
analysis_as_of: 2026-07-30T09:27:47+08:00
owner: AI Hedge Fund Manager
status: approved
decision_type: platform_operational_architecture
impact_scan_status: completed
unresolved_items: 0
scope:
  path: workspace/governance/operating-scope/ai-quant-lab-tmf-paper-1.1.0.yaml
  sha256: 0dd9f78de5bbb9ba9a4e4f02abf28a98adf062d13503be8b34f4121bdcdc0313
---

# 營運成功語意、夜盤安全層與治理終態強化

## 人類批准

基金經理人於2026-07-30表示「那都依照你的建議做」，明確批准先前提出的五項建議版：

1. 歷史AI Cost硬違規永久保留；只有在根因、修復、測試及影響掃描均以雜湊綁定證明後，
   才能標記為`remediated`，使它不再永久阻斷不相關的未來Repository Release。不得改寫、
   刪除、降低門檻或稱原違規沒有發生。
2. Automation Readiness除準時且完整的Terminal外，還必須驗證Outcome語意。只有
   `completed`、安全的`skipped_no_exposure`，以及具有零委託、零新增風險與完成對帳證據的
   `stopped_risk_rejected`可計入Canary；`control_plane_unknown`、
   `completed_with_major_anomaly`、`failed_closed`及`blocked_missing_dependency`不得計入。
3. Market／Portfolio／Risk／Execution／持倉／取消／停損／歸零／Reconcile構成交易安全關鍵
   路徑及不可變交易終態。Memory、Repository Audit、AI Cost、Research與Live Review改為
   非同步治理；其失敗可阻止下一次新風險或發佈，但不得阻止取消、停損、降低曝險、強制歸零，
   也不得回寫已安全完成的交易終態。
4. 夜盤歸零改為04:45準備檢查、04:50主要執行、04:52僅在缺少Start時的一次重試、
   04:55獨立安全檢查及05:00絕對零曝險。04:45後不得建立新風險；任何成本或治理失敗不得
   阻止安全動作。
5. Paper控制面狀態轉移可用「正式Codex Automation Tool成功設定精確Automation ID／狀態，
   隨後重新讀取本機設定並驗證定義雜湊」作為可稽核證據。這只證明Paper狀態轉移，不證明
   Scheduler已執行，也不得用於Live；Live仍需要獨立、機器可讀且更嚴格的Runtime證據。

## 取代與保留

- 本決定取代
  `workspace/decisions/2026-07-29-postmarket-contract-remediation.md`
  中「真實`unplanned_retries_exceeded`必須永久阻斷全部未來Repository Release」的唯一邊界。
- 原決定、原AI Cost Report、Observation、Incident、告警及Audit全部保留；本決定只新增
  受限的修復結案生命週期，不使用既有`ai-cost-supersede`分類更正契約。
- 本決定完成`workspace/decisions/2026-07-30-operational-qa-remediation.md`
  明列待基金經理人決定的四項架構問題，並新增Paper控制面證據邊界。

## 不變邊界

- Live維持關閉；不建立正式委託、不登入正式帳務、不使用真實資金。
- Paper仍為20萬元、最多一口、既有Risk絕對上限不變，Risk拒絕不可覆寫。
- 日盤、夜盤與跨午夜均為required；05:00後與週末均不得持倉。
- `control_plane_unknown`仍阻擋新風險；正式Tool更新加設定重讀只對Paper狀態轉移有效。
- Operational Canary不取代策略Edge、Paper成交品質、Live Readiness、費率證明、入金或
  第一次Live人類批准。

## 生效結果

- Report Tool 1.21.0、Risk Gate綁定1.1.0與Automation契約1.2.0已完成。
- 日盤既有排程與夜盤既有排程已透過正式Automation Tool更新；夜盤另建立獨立04:55安全層
  與05:00零曝險驗證，未直接修改Automation TOML。
- 正式契約離線E2E涵蓋13個日／夜盤排程、三個完整週期及主要失敗注入；全部Tool 303項測試通過。
- 歷史AI Cost違規原Report保留，已由唯一Remediation結案；Repository Audit共1912項檢查、
  0項阻斷失敗。
- 本次變更會重置Runtime Canary；仍須未來實際取得三個完整且語意成功的市場週期。這是
  Runtime證據累積，不代表本次平台同步未完成，也不授予Paper擴張或Live權限。
- Git同步仍依作業憲章在本任務最後執行；若同步失敗，本任務不得宣稱Repository完成。

## 決策影響掃描

- 初次掃描：
  `workspace/decision-impact-scans/2026-07-30-operational-semantic-and-night-safety-hardening-initial.yaml`
- 最終固定點重掃：
  `workspace/decision-impact-scans/2026-07-30-operational-semantic-and-night-safety-hardening-final.yaml`

