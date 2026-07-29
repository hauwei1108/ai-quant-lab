---
decision_id: tmf-experimental-paper-premarket-risk-rejection-20260729
created_at: 2026-07-29T08:45:05+08:00
owner: Risk Orchestration Agent／Governance Review Agent
status: approved
decision_type: routine_paper_risk_rejection_stop
impact_scan_status: completed
unresolved_items: 0
---

# 2026-07-29 TMF雙策略Experimental Paper盤前Risk拒絕決定

## 決定

接受Risk Tool對本次Portfolio Proposal的拒絕，不建立短效Authorization、不呼叫Broker Submit、不重跑Risk，20萬元Paper帳戶維持全現金。日盤曝險監控`ai-quant-lab-tmf-experimental-paper`維持`PAUSED`。

## 證據

- Context 1.4.0與Protocol 2.0.0雜湊、active-task／current-task鏡像、活動Model Routing 1.3.0與AI Cost 1.1.0均通過。
- 最新完整TMF日盤為2026-07-28；Market Agent判定`Bull × High`、信心0.95。
- Carry Signal為`flat`，Price Shock Signal為`long`；依固定`agreement_then_cash`規則選擇Price Shock，不依已實現損益選擇。
- Portfolio不可變決定為買進一口`TMF202608`，`LMT 41603`、`ROD`、保護停損`41311`；預定損失為`(41603-41311) × 10 + 80 = 3,000元`，未逾正常上限3,000元與絕對上限4,000元。
- Risk Tool拒絕，因Portfolio CLI建立的Proposal缺少Risk Policy 1.3要求的`risk_qualification.overnight_position`與`risk_qualification.weekend_position`布林欄位；壓力檢查因此亦未通過。
- Paper Snapshot顯示權益與可用保證金各200,000元、零口數、零部位；沒有Authorization、`client_order_id`或委託。

## 風險與後續

- Risk拒絕不可由Agent覆寫。不得人工修改不可變Proposal、借用其他Context資格或為趕開盤重跑。
- Governance Review須在平台開發模式修復Portfolio→Risk契約，使日內Proposal可明確攜帶`overnight_position: false`及`weekend_position: false`，並完成版本、測試、Registry、Audit與決策影響固定點。
- Tool Gap：`workspace/tool-gaps/2026-07-29-portfolio-risk-holding-period-qualification.md`，SHA-256 `bd32ecefbf601b564d4c60c03a9d93494a14019cb6a1443a16d5d8d62963090c`。
- 異常Outbox已由Gmail Connector送至已驗證帳號本人，Report CLI已保存去識別送達回執；正常結果未寄信。
- Daily Report：`reports/daily/2026-07-29/daily-summary-4eede4523141.md`，SHA-256 `4b7dda9740fa092462cee1d90a5e28801f3733279ccfb91306fb651fe233e595`。
- Audit：`reports/audit/2026-07-29/audit-30225b705ee5.json`，SHA-256 `699a1b99ac8967ed645689e365e21ce967b76002a24ca366a93ec0d689b203d2`；1,604項檢查全部通過，4項既有非阻塞缺口。

## 不變的安全邊界

- 未登入正式帳務、未查詢正式餘額／部位／委託、未啟用CA、未使用Simulation、未送正式委託、未建立Live Authorization或使用真實資金。
- 市場契約與官方保證金只作唯讀盤前證據，不擴大交易或帳務權限。
- 全帳戶最多一口、禁止MKT追價、LMT／ROD與保護停損要求維持不變。

## 決策影響掃描

- 初次掃描：`workspace/decision-impact-scans/tmf-risk-rejection-20260729-premarket-initial.yaml`。
- 固定點重掃：`workspace/decision-impact-scans/tmf-risk-rejection-20260729-premarket-final-rescan.yaml`，SHA-256 `4e69851f591ca65cb0fb0a6881bb862e4b10c8bdea385b1ac7ab6e60b0fb940c`。
- 更新需求：無。
- 未處理項目：0。
